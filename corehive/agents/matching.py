"""Matching agent — the shared Real-Time Search engine.

ONE function, `search_workspace()`, is used by BOTH product paths:
  - crisis:  a `need` searches for prior/concurrent `offer` messages
  - funding: a `funding_lead` searches for prior mentions of the funder

That single shared call is the core technical story of CoreHive: classify ->
search everything the workspace has ever said -> synthesize. Don't fork it.

Notes from the RTS docs that shape this code:
  - Bot tokens need an `action_token`, which only arrives on `message` /
    `app_mention` event payloads. We use the token from the triggering event
    and keep a small cache as a fallback for slash-command triggers.
  - Bot tokens can search PUBLIC channels (search:read.public). Private/IM
    search requires user tokens, which a demo doesn't need.
  - Rate limit is ~10 req/min with bursts, so calls go through a throttle.
  - Max 20 results per page; one page is plenty here.
"""

import logging
import threading
import time

from slack_sdk.errors import SlackApiError

from corehive import config, llm

log = logging.getLogger("corehive.matching")

# --- action_token cache -----------------------------------------------------

_token_lock = threading.Lock()
_latest_action_token = None


def remember_action_token(body):
    """Call on every incoming event; stashes the freshest action_token."""
    global _latest_action_token
    token = None
    if isinstance(body, dict):
        token = body.get("event", {}).get("action_token") or body.get("action_token")
    if token:
        with _token_lock:
            _latest_action_token = token
    return token


def cached_action_token():
    with _token_lock:
        return _latest_action_token


# --- throttle (RTS baseline is ~10 req/min) ---------------------------------

_throttle_lock = threading.Lock()
_last_call = 0.0
_MIN_INTERVAL = 6.0  # seconds between RTS calls => max 10/min


def _throttle():
    global _last_call
    with _throttle_lock:
        wait = _MIN_INTERVAL - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()


# --- the shared engine -------------------------------------------------------

_user_client = None


def _search_client(bot_client):
    """Prefer a user-token client: user tokens need NO action_token, so
    passive (non-@mention) messages can trigger searches. Bot tokens only
    work with an action_token, which Slack sends solely on events directed
    at the app (@mention / DM / assistant thread) — verified empirically."""
    global _user_client
    if config.SLACK_USER_TOKEN:
        if _user_client is None:
            from slack_sdk import WebClient

            _user_client = WebClient(token=config.SLACK_USER_TOKEN)
        return _user_client, False  # action_token not needed
    return bot_client, True


def search_workspace(client, query, action_token=None, limit=10,
                     context_channel_id=None):
    """Search everything the workspace has said, via assistant.search.context.

    Returns a list of normalized message hits:
    [{author, content, channel_id, message_ts, permalink, is_bot}, ...]
    """
    _throttle()
    payload = {
        "query": query,
        "limit": limit,
        "sort": "score",
        "channel_types": ["public_channel"],
        "content_types": ["messages"],
        "include_bots": True,  # seeded demo history is bot-posted
    }
    search_client, needs_action_token = _search_client(client)
    if needs_action_token:
        token = action_token or cached_action_token()
        if token:
            payload["action_token"] = token
        else:
            log.warning(
                "RTS with a bot token needs an action_token, and none is "
                "available for this trigger. Set SLACK_USER_TOKEN in .env "
                "(see SETUP_GUIDE step 2) or @mention the bot instead."
            )
    if context_channel_id:
        payload["context_channel_id"] = context_channel_id

    try:
        resp = search_client.api_call("assistant.search.context", json=payload)
    except SlackApiError as e:
        log.error("RTS search failed (%s) for query %r", e.response.get("error"), query)
        return []

    messages = (resp.get("results") or {}).get("messages", []) or []
    hits = []
    for m in messages:
        content = m.get("content", "") or ""
        # Skip CoreHive's own synthesis posts so the bot never "matches" itself
        if content.startswith("\U0001F41D"):  # 🐝
            continue
        hits.append({
            "author": m.get("author_name", "unknown"),
            "content": content,
            "channel_id": m.get("channel_id"),
            "message_ts": m.get("message_ts"),
            "permalink": m.get("permalink"),
            "is_bot": m.get("is_author_bot", False),
        })
    log.info("RTS query %r -> %d hits", query, len(hits))
    return hits


# --- LLM ranking on top of RTS results ---------------------------------------

RANK_SCHEMA = {
    "type": "object",
    "properties": {
        "match_found": {"type": "boolean"},
        "best_index": {
            "type": "integer",
            "description": "0-based index of the best matching candidate, "
                           "or -1 if none genuinely match.",
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "reason": {"type": "string", "description": "One sentence, plain English."},
    },
    "required": ["match_found", "best_index", "confidence", "reason"],
}

RANK_SYSTEM = """You match crisis-coordination messages for an NGO.
Given a NEED (or OFFER) and candidate messages found in the Slack workspace,
decide whether any candidate is a genuine counterpart: the same or a directly
substitutable resource, and a plausibly compatible location. A generic
thank-you or an unrelated resource is NOT a match. Be conservative: a wrong
match wastes a coordinator's time during a crisis."""


def rank_candidates(new_item, candidates):
    """Pick the genuinely-matching candidate (if any) from RTS hits."""
    if not candidates:
        return None
    numbered = "\n".join(
        f"[{i}] from {c['author']}: {c['content'][:300]}"
        for i, c in enumerate(candidates)
    )
    user_text = (
        f"NEW {new_item.get('intent', 'need').upper()}:\n"
        f"{new_item.get('summary') or new_item.get('text', '')}\n"
        f"resource: {new_item.get('resource_type')} | "
        f"location: {new_item.get('location')}\n\n"
        f"CANDIDATES:\n{numbered}"
    )
    try:
        verdict = llm.structured(RANK_SYSTEM, user_text, RANK_SCHEMA,
                                 tool_name="submit_match")
    except llm.LLMUnavailable:
        # Fallback: trust RTS relevance order, take the top hit
        return {"candidate": candidates[0], "confidence": "low",
                "reason": "Top keyword-relevance result (LLM unavailable)."}
    idx = verdict.get("best_index", -1)
    if verdict.get("match_found") and 0 <= idx < len(candidates):
        return {"candidate": candidates[idx],
                "confidence": verdict.get("confidence", "medium"),
                "reason": verdict.get("reason", "")}
    return None


# --- the two call sites (same engine, different queries) ----------------------

def match_crisis(client, classification, text, action_token=None,
                 exclude_ts=None):
    """For a need, find offers (and vice versa). Returns rank result or None."""
    counterpart = "offer" if classification["intent"] == "need" else "need"
    query = " ".join(filter(None, [
        counterpart,
        classification.get("resource_type", ""),
        classification.get("location", ""),
    ])) or text[:80]
    hits = search_workspace(client, query, action_token=action_token)
    hits = [h for h in hits if h["message_ts"] != exclude_ts]
    new_item = dict(classification)
    new_item["text"] = text
    return rank_candidates(new_item, hits)


_GENERIC_FUNDER_WORDS = {"foundation", "foundations", "family", "fund",
                         "funds", "trust", "the", "of", "and", "for",
                         "charitable", "community", "inc"}


def match_funder_history(client, funder_name, action_token=None,
                         exclude_ts=None):
    """For a funding lead, find every prior workspace mention of the funder.

    Search returns loose keyword/semantic matches, so keep only hits that
    actually mention the funder's distinctive name (e.g. 'Hillman'), not
    every message that happens to score against the query.
    """
    hits = search_workspace(client, funder_name, action_token=action_token)
    hits = [h for h in hits if h["message_ts"] != exclude_ts]
    distinctive = [w for w in funder_name.lower().split()
                   if w not in _GENERIC_FUNDER_WORDS]
    if not distinctive:
        return hits
    return [h for h in hits
            if any(w in h["content"].lower() for w in distinctive)]

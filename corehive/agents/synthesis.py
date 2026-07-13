"""Synthesis agent — merges Matching + Discovery output and acts on Slack:
threaded replies linking both sides of a match, canvas board updates,
coordinator escalations, cited funding summaries, human-gated outreach drafts.
"""

import json
import logging
import threading

from slack_sdk.errors import SlackApiError

from corehive import config, llm, store
from corehive.slack import blocks, canvas, util

log = logging.getLogger("corehive.synthesis")


def _post(client, channel, text, blocks_=None, thread_ts=None):
    try:
        return client.chat_postMessage(
            channel=channel, text=text, blocks=blocks_, thread_ts=thread_ts,
            unfurl_links=False,
        )
    except SlackApiError as e:
        log.error("postMessage to %s failed: %s", channel, e.response.get("error"))
        return None


def _named_channel(client, name):
    ch = util.resolve_channel(client, name)
    if ch:
        util.ensure_in_channel(client, ch)
    else:
        log.warning("channel #%s not found — create it in the workspace", name)
    return ch


# ---------------------------------------------------------------- crisis path

def handle_crisis(client, ctx):
    """ctx: classification, text, channel_id, message_ts, permalink, match,
    weather (optional)."""
    cls = ctx["classification"]
    item_id = store.add_item(
        kind=cls["intent"],
        resource_type=cls.get("resource_type"),
        location=cls.get("location"),
        urgency=cls.get("urgency"),
        text=ctx["text"],
        channel_id=ctx.get("channel_id"),
        message_ts=ctx.get("message_ts"),
        permalink=ctx.get("permalink"),
    )
    match = ctx.get("match")

    if match:
        c = match["candidate"]
        store.update_item(item_id, status="matched", matched_with=c.get("permalink"))
        # Reply in the triggering thread
        if ctx.get("channel_id") and ctx.get("message_ts"):
            _post(client, ctx["channel_id"],
                  "🐝 Good news — someone can help with this!",
                  blocks_=blocks.match_found_blocks(match, ctx.get("weather")),
                  thread_ts=ctx["message_ts"])
        # Reply in the counterpart's thread, linking back
        if c.get("channel_id") and c.get("message_ts") and ctx.get("permalink"):
            _post(client, c["channel_id"],
                  "🐝 Someone needs what you offered here.",
                  blocks_=blocks.offer_side_blocks(ctx["text"], ctx["permalink"]),
                  thread_ts=c["message_ts"])
    else:
        if ctx.get("channel_id") and ctx.get("message_ts"):
            _post(client, ctx["channel_id"],
                  "🐝 Got it — nothing found yet, I'm keeping watch.",
                  blocks_=blocks.no_match_blocks(
                      cls, escalation_seconds=config.ESCALATION_WINDOW_SECONDS),
                  thread_ts=ctx["message_ts"])
        if cls.get("urgency") == "high":
            timer = threading.Timer(
                config.ESCALATION_WINDOW_SECONDS, _escalate_if_unmatched,
                args=(client, item_id),
            )
            timer.daemon = True
            timer.start()

    canvas.update_board(client)
    return item_id


def _escalate_if_unmatched(client, item_id):
    item = store.get_item(item_id)
    if not item or item["status"] != "open":
        return
    store.update_item(item_id, status="escalated")
    ch = _named_channel(client, config.COORDINATOR_CHANNEL)
    if ch:
        _post(client, ch, "🚨 Urgent and still unanswered — someone should pick this up.",
              blocks_=blocks.escalation_blocks(item))
    canvas.update_board(client)
    log.info("escalated item %s", item_id)


# --------------------------------------------------------------- funding path

OUTREACH_SYSTEM = """You write a SHORT first-hello email for a small
community organization reaching out to a funder for the first time.
Very simple, warm, everyday English. Short sentences. No fancy words, no
exaggerated claims. 140 words max.

Rules:
- Use the organization name and mission you are given — do NOT write
  placeholders like [Your Organization Name].
- Mention one or two CONCRETE recent activities from the "recent work"
  context so the email feels real, not templated.
- If the funder's location or focus is given, acknowledge it in one line.
- The only allowed placeholder is [Your Name] in the sign-off.
- End by asking if they would like to see a full proposal.
Output only the email body."""


def _recent_work_summary(limit=6):
    """A few bullet points about what the org has actually been doing,
    pulled from the store — makes outreach drafts concrete."""
    lines = []
    for i in store.list_items(limit=limit):
        if i["kind"] == "need":
            what = i.get("resource_type") or (i.get("text") or "")[:50]
            loc = f" in {i['location']}" if i.get("location") else ""
            lines.append(f"- coordinated a request for {what}{loc}"
                         + (" (matched with a local donor)"
                            if i["status"] == "matched" else ""))
        elif i["kind"] == "offer":
            what = i.get("resource_type") or (i.get("text") or "")[:50]
            lines.append(f"- community members offered {what}")
    return "\n".join(lines) or "- day-to-day mutual aid coordination"


def handle_funding(client, ctx):
    """ctx: classification, text, permalink, history (RTS hits), discovery."""
    cls = ctx["classification"]
    funder = cls.get("funder_name") or ""
    history = ctx.get("history") or []
    status = "prior_contact" if history else "researching"

    existing = store.find_funder(funder) if funder else None
    if existing:
        store.update_item(existing["item_id"], status=status,
                          permalink=ctx.get("permalink") or existing.get("permalink"))
        item_id = existing["item_id"]
    else:
        item_id = store.add_item(
            kind="funding_lead", status=status, funder_name=funder or None,
            text=ctx["text"], channel_id=ctx.get("channel_id"),
            message_ts=ctx.get("message_ts"), permalink=ctx.get("permalink"),
        )

    ch = _named_channel(client, config.FUNDRAISING_CHANNEL)
    if not ch:
        return item_id
    # If the trigger happened IN the fundraising channel, answer in its thread
    # instead of piling look-alike posts into the channel.
    thread_anchor = (ctx.get("message_ts")
                     if ctx.get("channel_id") == ch else None)
    resp = _post(client, ch,
                 f"🐝 Funder check: {funder or cls.get('cause') or 'lead'}",
                 blocks_=blocks.funding_summary_blocks(
                     funder, cls.get("cause"), history, ctx.get("discovery"),
                     source_permalink=None if thread_anchor else ctx.get("permalink")),
                 thread_ts=thread_anchor)
    if not resp:
        return item_id
    thread_anchor = thread_anchor or resp["ts"]

    # Outreach draft: ONLY for fresh funders (no prior contact). One person,
    # reviewed and sent by a human via the email button. Never auto, never bulk.
    if funder and not history:
        foundations = (ctx.get("discovery") or {}).get("foundations", [])
        funder_facts = ""
        if foundations:
            f0 = foundations[0]
            funder_facts = (f"{f0.get('name')} — {f0.get('city') or ''} "
                            f"{f0.get('state') or ''}").strip()
        try:
            draft = llm.generate(
                OUTREACH_SYSTEM,
                f"Funder: {funder}\n"
                f"Funder public record: {funder_facts or 'n/a'}\n"
                f"Our organization: {config.ORG_NAME}\n"
                f"Our mission: {config.ORG_MISSION}\n"
                f"Our recent work:\n{_recent_work_summary()}\n"
                f"Why we're reaching out: {ctx['text'][:300]}\n"
                f"Cause: {cls.get('cause') or 'community mutual aid'}",
            )
        except llm.LLMUnavailable as e:
            draft = None
            log.error("outreach draft generation failed: %s", e)
            _post(client, ch,
                  f"🐝 ⚠️ I couldn't write the draft email for *{funder}* "
                  f"(AI error: {str(e)[:120]}). Check TRIAGE_MODEL/SYNTH_MODEL "
                  f"in .env, restart, and try again.",
                  thread_ts=thread_anchor)
        if draft:
            draft_resp = _post(client, ch, f"✍️ Draft email for {funder}",
                               blocks_=blocks.outreach_draft_blocks(funder, draft),
                               thread_ts=thread_anchor)
            if draft_resp:
                store.set_meta(
                    f"outreach:{ch}:{draft_resp['ts']}",
                    json.dumps({"funder": funder, "draft": draft}),
                )

    canvas.update_board(client)
    return item_id


def get_outreach_draft(channel_id, message_ts):
    """Look up the stored draft for an outreach message (button/reaction)."""
    raw = store.get_meta(f"outreach:{channel_id}:{message_ts}")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"funder": raw, "draft": ""}  # legacy format


def handle_outreach_approval(client, channel_id, message_ts, user_id):
    """Reaction handler: ✅ on a draft marks it approved."""
    info = get_outreach_draft(channel_id, message_ts)
    if not info:
        return False
    _post(client, channel_id,
          f"🐝 <@{user_id}> approved the draft for *{info['funder']}*. "
          f"Use the *✉️ Review & send email* button when you're ready — "
          f"it goes to one person, and only when you click Send.",
          thread_ts=message_ts)
    return True

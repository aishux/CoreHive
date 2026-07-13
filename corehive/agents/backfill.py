"""Backfill agent — `/corehive sync` puts EXISTING channel history on the board.

Reads every public channel the bot is in, triages each past message (from any
person or persona), and adds needs / offers / funders to the store so the
Canvas board shows the whole picture — not just messages that arrived while
the app was running. Indexing only: no replies are posted and no escalation
timers start.
"""

import logging

from slack_sdk.errors import SlackApiError

from corehive import config, store
from corehive.agents import triage
from corehive.slack import canvas, util

log = logging.getLogger("corehive.backfill")

# CoreHive's own posts start with these markers — never index them
_OWN_MARKERS = ("\U0001F41D", "✍", "\U0001F6A8", "✉")  # 🐝 ✍ 🚨 ✉

_SKIP_CHANNELS = {config.BOARD_CHANNEL, config.COORDINATOR_CHANNEL}


def sync_history(client, per_channel_limit=100):
    """Triage past messages in all bot channels into the store. Returns stats."""
    stats = {"channels": 0, "scanned": 0, "added": 0, "already_tracked": 0}
    try:
        convs = client.users_conversations(types="public_channel", limit=200,
                                           exclude_archived=True)
        channels = convs.get("channels", [])
    except SlackApiError as e:
        log.error("users.conversations failed: %s", e.response.get("error"))
        return stats

    for ch in channels:
        ch_id, ch_name = ch["id"], ch["name"]
        if ch_name in _SKIP_CHANNELS:
            continue
        stats["channels"] += 1
        try:
            resp = client.conversations_history(channel=ch_id,
                                                limit=per_channel_limit)
        except SlackApiError as e:
            log.warning("history for #%s failed: %s", ch_name,
                        e.response.get("error"))
            continue

        for msg in resp.get("messages", []):
            if msg.get("subtype") not in (None, "bot_message"):
                continue
            if msg.get("thread_ts") and msg["thread_ts"] != msg["ts"]:
                continue  # thread replies aren't standalone items
            text = (msg.get("text") or "").strip()
            if not text or text.startswith(_OWN_MARKERS):
                continue
            if store.find_by_message(ch_id, msg["ts"]):
                stats["already_tracked"] += 1
                continue

            stats["scanned"] += 1
            cls = triage.classify(text, channel_name=ch_name)
            intent = cls["intent"]
            if intent not in ("need", "offer", "funding_lead"):
                continue

            permalink = util.get_permalink(client, ch_id, msg["ts"])
            if intent == "funding_lead":
                if not cls.get("funder_name"):
                    continue
                if store.find_funder(cls["funder_name"]):
                    stats["already_tracked"] += 1
                    continue
                store.add_item(
                    "funding_lead", status="researching",
                    funder_name=cls["funder_name"], text=text,
                    channel_id=ch_id, message_ts=msg["ts"], permalink=permalink,
                )
            else:
                # If a live item was already matched AGAINST this message,
                # show this side as matched too instead of "still waiting".
                counterpart = store.find_matched_with(permalink)
                store.add_item(
                    intent,
                    status="matched" if counterpart else "open",
                    matched_with=(counterpart or {}).get("permalink"),
                    resource_type=cls.get("resource_type"),
                    location=cls.get("location"), urgency=cls.get("urgency"),
                    text=text, channel_id=ch_id, message_ts=msg["ts"],
                    permalink=permalink,
                )
            stats["added"] += 1
            log.info("backfilled %s from #%s: %s", intent, ch_name, text[:60])

    canvas.update_board(client)
    return stats

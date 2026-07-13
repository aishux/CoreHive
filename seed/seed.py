"""Seed the sandbox with realistic NGO Slack history before the demo.

Messages are posted AS named personas (custom display name + human avatar)
using the bot's `chat:write.customize` scope, so the history looks like a real
team wrote it. A small "APP" badge remains next to the name — that's expected
for seeded demo data and judges know it.

Usage (from the repo root, with your venv active and .env filled in):

    python seed/seed.py --list                      # preview what would post
    python seed/seed.py --all                       # seed every channel
    python seed/seed.py --channels help-available,fundraising
    python seed/seed.py --reset --all               # FULL reset: delete all
                                                    # bot + your own messages,
                                                    # the Canvas board and the
                                                    # local db, then re-seed
    python seed/seed.py --wipe --all                # wipe messages + re-seed
    python seed/seed.py --wipe --channels random    # wipe one extra channel

--wipe deletes every bot-posted message AND every message you posted yourself
(via your SLACK_USER_TOKEN — needs the chat:write user scope from
manifest.json). Messages from OTHER people can't be deleted by anyone but
them; those are skipped and counted. --reset additionally deletes the Canvas
board and corehive.db. Stop app.py before a --reset, restart it after.

The app ignores bot-authored messages, so seeding never triggers pipelines.
The matching engine still finds seeded history later via Real-Time Search
(include_bots=True).
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from corehive import config

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed_data.json")

CUSTOMIZE_HELP = """
The bot token is missing the `chat:write.customize` scope (needed to post as
named personas). One-time fix:
  1. https://api.slack.com/apps -> your CoreHive app -> App Manifest
  2. In the JSON, add "chat:write.customize" to oauth_config.scopes.bot
     (this repo's manifest.json already has it — you can paste the whole file)
  3. Save changes, then follow the banner prompt to REINSTALL the app
     (Install App -> Reinstall). The bot token normally stays the same;
     if it changed, update SLACK_BOT_TOKEN in .env.
  4. Re-run this script.
"""


def load_data():
    with open(DATA_PATH, encoding="utf-8") as f:
        return json.load(f)


def resolve_channels(client):
    """name -> id for all public channels."""
    out = {}
    cursor = None
    while True:
        resp = client.conversations_list(types="public_channel", limit=200,
                                         cursor=cursor, exclude_archived=True)
        for ch in resp["channels"]:
            out[ch["name"]] = ch["id"]
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    return out


def _delete_one(bot, user, ch_id, msg, delay):
    """Try to delete one message: bot messages with the bot token, human
    messages with the user token (works only for YOUR OWN messages — Slack
    forbids deleting other people's). Returns 'deleted', 'skipped' or 'noscope'."""
    client = bot if msg.get("bot_id") else user
    if client is None:
        return "skipped"
    try:
        client.chat_delete(channel=ch_id, ts=msg["ts"])
        time.sleep(delay)
        return "deleted"
    except SlackApiError as e:
        err = e.response.get("error")
        if err == "missing_scope":
            return "noscope"
        return "skipped"  # cant_delete_message (someone else's) / already gone


def wipe_channel(bot, user, name, ch_id, delay):
    """Delete every bot message AND every message you posted yourself in this
    channel (incl. thread replies). Other people's messages can't be touched."""
    deleted = skipped = 0
    noscope = False
    cursor = None
    print(f"\nWiping #{name}…")
    while True:
        resp = bot.conversations_history(channel=ch_id, limit=200, cursor=cursor)
        for msg in resp["messages"]:
            # delete thread replies first, then the parent
            if msg.get("reply_count"):
                try:
                    replies = bot.conversations_replies(
                        channel=ch_id, ts=msg["ts"], limit=200)
                    for rm in replies["messages"][1:]:
                        result = _delete_one(bot, user, ch_id, rm, delay)
                        deleted += result == "deleted"
                        skipped += result == "skipped"
                        noscope |= result == "noscope"
                except SlackApiError:
                    pass
            result = _delete_one(bot, user, ch_id, msg, delay)
            deleted += result == "deleted"
            skipped += result == "skipped"
            noscope |= result == "noscope"
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    line = f"  deleted {deleted} messages"
    if skipped:
        line += f" ({skipped} skipped — other people's messages can't be deleted)"
    print(line)
    if noscope:
        print("  ⚠️  your user token lacks the chat:write scope, so YOUR own "
              "messages were left in place.\n"
              "     Fix: App Manifest -> paste this repo's manifest.json -> "
              "Save -> reinstall -> re-copy the User OAuth Token into .env.")
    return deleted


def reset_local_state(bot):
    """Delete the Canvas board and the local database — a factory reset."""
    from corehive import store
    canvas_id = store.get_meta("canvas_id")
    if canvas_id:
        try:
            bot.api_call("canvases.delete", json={"canvas_id": canvas_id})
            print("Deleted the old Canvas board.")
        except SlackApiError as e:
            print(f"(couldn't delete old canvas: {e.response.get('error')})")
    if os.path.exists(config.DB_PATH):
        os.remove(config.DB_PATH)
        print(f"Deleted {config.DB_PATH} (board/state reset).")


def main():
    parser = argparse.ArgumentParser(description="Seed CoreHive demo messages")
    parser.add_argument("--all", action="store_true", help="seed every channel in the data file")
    parser.add_argument("--channels", default="", help="comma-separated channel names (no #)")
    parser.add_argument("--delay", type=float, default=1.2, help="seconds between posts/deletes")
    parser.add_argument("--list", action="store_true", help="preview only, post nothing")
    parser.add_argument("--wipe", action="store_true",
                        help="first delete all bot messages AND your own "
                             "messages in the target channels")
    parser.add_argument("--reset", action="store_true",
                        help="full factory reset: --wipe + delete the Canvas "
                             "board + delete the local database")
    args = parser.parse_args()
    if args.reset:
        args.wipe = True

    data = load_data()
    all_channels = data["channels"]
    personas = data.get("personas", {})

    if args.list:
        for name, msgs in all_channels.items():
            print(f"\n#{name}  ({len(msgs)} messages)")
            for m in msgs:
                who = personas.get(m.get("author", ""), {}).get("username", "CoreHive")
                text = m["text"]
                print(f"  • [{who}] {text[:80]}…" if len(text) > 80 else f"  • [{who}] {text}")
        print("\nLive demo messages (type these yourself, don't seed):")
        for k, v in data["live_demo_messages"].items():
            if not k.startswith("_"):
                print(f"  [{k}] {v}")
        return

    if args.all:
        targets = list(all_channels.keys())
    elif args.channels:
        targets = [c.strip().lstrip("#") for c in args.channels.split(",") if c.strip()]
    elif args.wipe:
        targets = list(all_channels.keys())  # wipe-only defaults to all seed channels
    else:
        parser.error("pass --all or --channels a,b,c (or --list / --wipe / --reset)")
        return

    if not config.SLACK_BOT_TOKEN:
        sys.exit("SLACK_BOT_TOKEN missing — fill in your .env first.")

    client = WebClient(token=config.SLACK_BOT_TOKEN)
    channel_ids = resolve_channels(client)

    missing = [t for t in targets if t not in channel_ids]
    if missing:
        sys.exit(
            f"These channels don't exist yet: {', '.join('#' + m for m in missing)}\n"
            f"Create them in Slack (public channels), then re-run. "
            f"See SETUP_GUIDE.md step 5."
        )

    for name in targets:
        try:
            client.conversations_join(channel=channel_ids[name])
        except SlackApiError as e:
            if e.response.get("error") != "already_in_channel":
                print(f"warning: couldn't join #{name}: {e.response.get('error')}")

    if args.wipe:
        user_client = (WebClient(token=config.SLACK_USER_TOKEN)
                       if config.SLACK_USER_TOKEN else None)
        if user_client is None:
            print("note: SLACK_USER_TOKEN not set — only bot messages will "
                  "be wiped, your own messages will stay.")
        total = sum(wipe_channel(client, user_client, n, channel_ids[n], args.delay)
                    for n in targets)
        print(f"\nWipe complete — {total} messages removed.")
        if args.reset:
            reset_local_state(client)
            print("Reminder: restart app.py so it starts from the clean state.")
        if not (args.all or args.channels):
            print("(wipe-only mode: nothing re-posted. Add --all to re-seed.)")
            return

    posted = 0
    for name in targets:
        msgs = all_channels.get(name, [])
        if not msgs:
            print(f"(no seed messages defined for #{name}, skipping)")
            continue
        ch_id = channel_ids[name]
        print(f"\nSeeding #{name} ({len(msgs)} messages)…")
        for m in msgs:
            persona = personas.get(m.get("author", ""), {})
            kwargs = {"channel": ch_id, "text": m["text"]}
            if persona:
                kwargs["username"] = persona["username"]
                kwargs["icon_url"] = persona["icon_url"]
            try:
                client.chat_postMessage(**kwargs)
                posted += 1
                who = persona.get("username", "CoreHive")
                text = m["text"]
                print(f"  ✓ [{who}] {text[:65]}…" if len(text) > 65 else f"  ✓ [{who}] {text}")
            except SlackApiError as e:
                err = e.response.get("error")
                if err == "missing_scope":
                    sys.exit(CUSTOMIZE_HELP)
                print(f"  ✗ failed: {err}")
            time.sleep(args.delay)

    print(f"\nDone — {posted} messages posted as {len(personas)} personas.")
    print("Give Slack search ~a minute to index them, then start your demo.")
    print("Live demo messages to type yourself:")
    for k, v in data["live_demo_messages"].items():
        if not k.startswith("_"):
            print(f"  [{k}] {v}")


if __name__ == "__main__":
    main()

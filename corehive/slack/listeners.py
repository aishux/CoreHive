"""All Slack surfaces: passive channel listener, /corehive slash command,
@mentions, the AI-assistant pane, and the ✅ outreach-approval reaction.

Heavy work runs on daemon threads so events are acked immediately and Slack
never re-delivers because a pipeline was slow.
"""

import logging
import threading
from collections import deque

from corehive import config, llm, store
from corehive.agents import graph, matching
from corehive.slack import canvas, util

log = logging.getLogger("corehive.listeners")

BOT_USER_ID = {"id": None}  # filled in by app.py after auth_test

_seen = deque(maxlen=500)  # (channel, ts) dedupe for Slack event retries


def _dedupe(channel, ts):
    key = (channel, ts)
    if key in _seen:
        return True
    _seen.append(key)
    return False


def _in_background(fn, *args, **kwargs):
    t = threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True)
    t.start()


# ------------------------------------------------------------- Q&A (Slack AI)

ANSWER_SYSTEM = """You are CoreHive, a Slack helper for a community aid group.
Answer the question using ONLY the provided workspace search results and
tracked items. Write in very simple, everyday English — short sentences, no
jargon, as if talking to a busy volunteer. Cite Slack permalinks inline like
<URL|source> for every fact that came from a message. If the context doesn't
contain the answer, say so plainly. Keep it under 120 words. Use Slack mrkdwn
(*bold*, bullets), not Markdown headers."""


def answer_question(client, question, action_token=None):
    hits = matching.search_workspace(client, question, action_token=action_token)
    hit_lines = "\n".join(
        f"- {h['author']}: {h['content'][:250]} (permalink: {h['permalink']})"
        for h in hits[:8]
    ) or "(no workspace search results)"
    items = store.list_items(limit=20)
    item_lines = "\n".join(
        f"- [{i['kind']}/{i['status']}] {i.get('resource_type') or i.get('funder_name') or (i.get('text') or '')[:60]}"
        f" {'(URGENT)' if i.get('urgency') == 'high' else ''} (permalink: {i.get('permalink')})"
        for i in items
    ) or "(nothing tracked yet)"
    try:
        return llm.generate(
            ANSWER_SYSTEM,
            f"Question: {question}\n\nWorkspace search results:\n{hit_lines}\n\n"
            f"CoreHive tracked items:\n{item_lines}",
        )
    except llm.LLMUnavailable:
        if hits:
            return "🐝 Top workspace matches:\n" + "\n".join(
                f"• <{h['permalink']}|{h['content'][:80]}…> — {h['author']}"
                for h in hits[:5]
            )
        return "🐝 I couldn't find anything relevant in the workspace for that."


# ----------------------------------------------------------------- registrar

def register(app):
    client = app.client

    # ---- passive channel listener (auto-triage) ----
    @app.event("message")
    def on_message(body, event, logger):
        matching.remember_action_token(body)  # every event refreshes the token
        if event.get("subtype") or event.get("bot_id"):
            return
        text = (event.get("text") or "").strip()
        if not text:
            return
        channel = event.get("channel")
        ts = event.get("ts")
        if _dedupe(channel, ts):
            return
        # @mentions are handled by the app_mention listener
        if BOT_USER_ID["id"] and f"<@{BOT_USER_ID['id']}>" in text:
            return

        channel_type = event.get("channel_type", "")
        token = matching.remember_action_token(body)

        if channel_type == "im":
            # DM to the bot = ask a question (assistant threads also land here
            # but are picked up by the Assistant middleware first)
            def _dm():
                answer = answer_question(client, text, action_token=token)
                client.chat_postMessage(channel=channel, text=answer,
                                        thread_ts=event.get("thread_ts"))
            _in_background(_dm)
            return

        ch_name = util.channel_name(client, channel)
        _in_background(
            graph.run_pipeline, client, text,
            channel_id=channel, message_ts=ts, channel_name=ch_name,
            author=event.get("user", ""), action_token=token,
        )

    # ---- @CoreHive mention: needs/offers/funding run the FULL pipeline
    # (the mention event carries an action_token, so bot-token search works
    # here even without SLACK_USER_TOKEN); anything else is Q&A ----
    @app.event("app_mention")
    def on_mention(body, event, say):
        token = matching.remember_action_token(body)
        text = (event.get("text") or "")
        if BOT_USER_ID["id"]:
            text = text.replace(f"<@{BOT_USER_ID['id']}>", "").strip()
        if not text:
            say(text="🐝 Ask me about open needs, offers, or funder history — "
                     "or use `/corehive help`.",
                thread_ts=event.get("ts"))
            return

        def _handle():
            from corehive.agents import triage
            cls = triage.classify(text, author=event.get("user", ""))
            # Run the pipeline only for real actionable items: a need/offer,
            # or funder talk that NAMES a funder. Everything else — including
            # questions like "which funders have we contacted?" — gets a
            # cited Q&A answer instead.
            actionable = cls["intent"] in ("need", "offer") or (
                cls["intent"] == "funding_lead" and cls.get("funder_name"))
            if actionable:
                ch_name = util.channel_name(client, event["channel"])
                graph.run_pipeline(
                    client, text, channel_id=event["channel"],
                    message_ts=event["ts"], channel_name=ch_name,
                    author=event.get("user", ""), action_token=token,
                )
            else:
                answer = answer_question(client, text, action_token=token)
                say(text=f"🐝 {answer}", thread_ts=event.get("ts"))
        _in_background(_handle)

    # ---- /corehive slash command ----
    @app.command("/corehive")
    def on_command(ack, command, respond):
        args = (command.get("text") or "").strip()
        sub, _, rest = args.partition(" ")
        sub = sub.lower()
        rest = rest.strip()
        channel_id = command["channel_id"]
        user_id = command["user_id"]

        if sub in ("", "help"):
            ack(
                "🐝 *CoreHive* — `/corehive need <text>` · `/corehive offer <text>`"
                " · `/corehive find-funders <cause>` · `/corehive board`"
                " · `/corehive sync` (put existing channel history on the board)"
                " · `/corehive status`\nOr just post in a channel I'm in —"
                " I triage everything automatically."
            )
            return

        if sub == "sync":
            ack("🐝 Reading the channel history — everyone's past needs, "
                "offers and funders will be added to the board. This takes "
                "a minute…")

            def _sync():
                from corehive.agents import backfill
                stats = backfill.sync_history(client)
                respond(
                    f"🐝 Sync done: looked at {stats['scanned']} new messages "
                    f"across {stats['channels']} channels, added "
                    f"*{stats['added']}* items to the board "
                    f"({stats['already_tracked']} were already tracked). "
                    f"Board: {canvas.board_url() or 'run `/corehive board`'}"
                )
            _in_background(_sync)
            return

        if sub == "status":
            items = store.list_items(limit=100)
            needs = sum(1 for i in items if i["kind"] == "need")
            offers = sum(1 for i in items if i["kind"] == "offer")
            funders = sum(1 for i in items if i["kind"] == "funding_lead")
            matched = sum(1 for i in items if i["status"] == "matched")
            ack(f"🐝 Tracking *{needs}* needs, *{offers}* offers, "
                f"*{funders}* funders · *{matched}* matched. "
                f"Board: {canvas.board_url() or 'run `/corehive board` first'}")
            return

        if sub == "board":
            ack("🐝 Setting up the CoreHive board…")

            def _board():
                canvas.ensure_board(client)
                canvas.update_board(client)
                url = canvas.board_url()
                respond(f"🐝 Board ready: {url}" if url
                        else "⚠️ Couldn't create the canvas — check the "
                             "`canvases:write` scope and #"
                             f"{config.BOARD_CHANNEL} exists.")
            _in_background(_board)
            return

        if sub in ("need", "offer", "find-funders"):
            if not rest:
                ack(f"Usage: `/corehive {sub} <describe it>`")
                return
            ack(f"🐝 On it — processing your *{sub}* now…")

            def _run():
                # Post the request as a visible anchor message so replies
                # can thread onto it (slash command text isn't a message).
                label = "request" if sub == "need" else (
                    "offer" if sub == "offer" else "funder search")
                anchor = client.chat_postMessage(
                    channel=channel_id,
                    text=f"🐝 New {label} via /corehive from <@{user_id}>:\n>{rest}",
                )
                forced = "funding_lead" if sub == "find-funders" else sub
                ch_name = util.channel_name(client, channel_id)
                result = graph.run_pipeline(
                    client, rest, channel_id=channel_id,
                    message_ts=anchor["ts"], channel_name=ch_name,
                    author=user_id, forced_intent=forced,
                )
                log.info("slash pipeline result: %s", result)
            _in_background(_run)
            return

        ack(f"🐝 Unknown subcommand `{sub}` — try `/corehive help`.")

    # ---- ✅ reaction approves an outreach draft (human gate) ----
    @app.event("reaction_added")
    def on_reaction(event):
        if event.get("reaction") != "white_check_mark":
            return
        item = event.get("item", {})
        if item.get("type") != "message":
            return
        from corehive.agents import synthesis
        _in_background(
            synthesis.handle_outreach_approval, client,
            item.get("channel"), item.get("ts"), event.get("user"),
        )

    # ---- ✉️ email button: open a review modal prefilled with the draft ----
    @app.action("open_email_modal")
    def on_open_email_modal(ack, body):
        ack()
        from corehive import config as cfg
        from corehive.agents import synthesis
        channel_id = body["channel"]["id"]
        msg = body.get("message", {})
        msg_ts = msg.get("ts")
        thread_ts = msg.get("thread_ts") or msg_ts
        user_id = body["user"]["id"]
        info = synthesis.get_outreach_draft(channel_id, msg_ts)

        if not info:
            client.chat_postEphemeral(
                channel=channel_id, user=user_id, thread_ts=thread_ts,
                text="🐝 Sorry, I can't find this draft any more (the app was "
                     "probably restarted with a fresh database). Run the "
                     "funder check again to get a new draft.")
            return
        if not cfg.email_configured():
            client.chat_postEphemeral(
                channel=channel_id, user=user_id, thread_ts=thread_ts,
                text="✉️ Email isn't set up yet. Add SMTP_HOST, SMTP_USER and "
                     "SMTP_PASS to your .env and restart the app — see "
                     "SETUP_GUIDE.md, the 'Let CoreHive send email' section.")
            return

        client.views_open(
            trigger_id=body["trigger_id"],
            view={
                "type": "modal",
                "callback_id": "outreach_email_modal",
                "private_metadata": f"{channel_id}|{thread_ts}",
                "title": {"type": "plain_text", "text": "Send intro email"},
                "submit": {"type": "plain_text", "text": "Send"},
                "close": {"type": "plain_text", "text": "Cancel"},
                "blocks": [
                    {"type": "input", "block_id": "to",
                     "label": {"type": "plain_text",
                               "text": "To (one email address)"},
                     "element": {"type": "plain_text_input", "action_id": "v",
                                 "placeholder": {"type": "plain_text",
                                                 "text": "name@example.org"}}},
                    {"type": "input", "block_id": "subject",
                     "label": {"type": "plain_text", "text": "Subject"},
                     "element": {"type": "plain_text_input", "action_id": "v",
                                 "initial_value":
                                     f"Hello from our team — {info['funder']}"}},
                    {"type": "input", "block_id": "body",
                     "label": {"type": "plain_text", "text": "Email text"},
                     "element": {"type": "plain_text_input", "action_id": "v",
                                 "multiline": True,
                                 "initial_value": info.get("draft", "")}},
                    {"type": "context", "elements": [{
                        "type": "mrkdwn",
                        "text": "Goes to *one person only*. Nothing is sent "
                                "until you click *Send*."}]},
                ],
            },
        )

    @app.view("outreach_email_modal")
    def on_email_submit(ack, body, view):
        import re
        vals = view["state"]["values"]
        to = (vals["to"]["v"]["value"] or "").strip()
        subject = (vals["subject"]["v"]["value"] or "").strip()
        email_body = vals["body"]["v"]["value"] or ""
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
            ack(response_action="errors",
                errors={"to": "That doesn't look like an email address."})
            return
        ack()
        channel_id, thread_ts = view["private_metadata"].split("|", 1)
        user_id = body["user"]["id"]

        def _send():
            from corehive import emailer
            try:
                emailer.send_email(to, subject, email_body)
                client.chat_postMessage(
                    channel=channel_id, thread_ts=thread_ts,
                    text=f"🐝 ✉️ Done! <@{user_id}> sent the email to "
                         f"{to}. One person, checked and sent by a human.")
            except Exception as e:  # noqa: BLE001 - report, don't crash
                client.chat_postMessage(
                    channel=channel_id, thread_ts=thread_ts,
                    text=f"🐝 ⚠️ The email to {to} did not go out: {e}")
        _in_background(_send)

    # ---- Slack AI assistant pane ----
    try:
        from slack_bolt import Assistant

        assistant = Assistant()

        @assistant.thread_started
        def on_thread_started(say, set_suggested_prompts):
            say("🐝 Hi! I'm CoreHive. I match needs with offers across your "
                "whole workspace and remember every funder conversation. "
                "Ask me anything — every answer is cited.")
            set_suggested_prompts(prompts=[
                {"title": "Open needs",
                 "message": "What open needs do we have right now, and which are urgent?"},
                {"title": "Funder history",
                 "message": "Which funders have we already contacted, and what happened?"},
                {"title": "Available offers",
                 "message": "What offers of help are currently available?"},
            ])

        @assistant.user_message
        def on_assistant_message(body, payload, say, set_status):
            token = matching.remember_action_token(body)
            set_status("is searching the workspace…")
            question = payload.get("text", "")
            answer = answer_question(client, question, action_token=token)
            say(answer)

        app.use(assistant)
        log.info("assistant pane enabled")
    except Exception as e:  # noqa: BLE001 - older bolt versions lack Assistant
        log.warning("assistant pane not enabled: %s", e)

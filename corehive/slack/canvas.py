"""The CoreHive board — one shared Canvas with both product surfaces on it:
a live needs/offers section and a funder pipeline section. One board, not
two, because both run on the same engine.

Canvas markdown supports headings/lists but not tables, so rows are bullets.
"""

import logging

from slack_sdk.errors import SlackApiError

from corehive import config, store
from corehive.slack import util

log = logging.getLogger("corehive.canvas")

_STATUS_EMOJI = {
    "open": "🔴 Still waiting",
    "matched": "✅ Helper found",
    "escalated": "🚨 Urgent — needs a person now",
    "researching": "🟡 Looking into it",
    "prior_contact": "🟠 We talked to them before — check first",
    "contacted": "🔵 Contacted",
}


def _clean(text):
    """Keep table cells on one line and free of pipe characters."""
    return (text or "").replace("|", "/").replace("\n", " ").strip()


def _board_markdown():
    lines = ["# 🐝 CoreHive Board",
             "_Who needs help, who can help, and our funder list. "
             "Updates by itself._",
             "", "## 🚨 Needs & Offers", ""]
    crisis = [i for i in store.list_items() if i["kind"] in ("need", "offer")]
    if not crisis:
        lines.append("_Nothing tracked yet._")
    else:
        lines += ["| Type | What | Where | Urgent? | Status | Message |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for item in crisis:
            status = _STATUS_EMOJI.get(item["status"], item["status"])
            what = _clean(item.get("resource_type")
                          or (item.get("text") or "")[:50])
            loc = _clean(item.get("location")) or "—"
            urgent = "⚡ yes" if item.get("urgency") == "high" else "no"
            link = (f"[open]({item['permalink']})"
                    if item.get("permalink") else "—")
            lines.append(f"| {item['kind'].upper()} | **{what}** | {loc} "
                         f"| {urgent} | {status} | {link} |")

    lines += ["", "## 💰 Funders",
              "_Found → Looking into it → Contacted → Gave money / Said no_", ""]
    funders = store.list_items(kind="funding_lead")
    if not funders:
        lines.append("_No funders tracked yet._")
    else:
        lines += ["| Funder | Status | Source |",
                  "| --- | --- | --- |"]
        for item in funders:
            status = _STATUS_EMOJI.get(item["status"], item["status"])
            name = _clean(item.get("funder_name")
                          or (item.get("text") or "")[:50])
            link = (f"[open]({item['permalink']})"
                    if item.get("permalink") else "—")
            lines.append(f"| **{name}** | {status} | {link} |")
    return "\n".join(lines)


def ensure_board(client):
    """Create the canvas once, share it to the board channel, cache its id."""
    canvas_id = store.get_meta("canvas_id")
    if canvas_id:
        return canvas_id
    try:
        resp = client.api_call("canvases.create", json={
            "title": "CoreHive Board",
            "document_content": {"type": "markdown", "markdown": _board_markdown()},
        })
        canvas_id = resp["canvas_id"]
    except SlackApiError as e:
        log.error("canvases.create failed: %s", e.response.get("error"))
        return None
    store.set_meta("canvas_id", canvas_id)

    board_ch = util.resolve_channel(client, config.BOARD_CHANNEL)
    if board_ch:
        util.ensure_in_channel(client, board_ch)
        try:
            client.api_call("canvases.access.set", json={
                "canvas_id": canvas_id,
                "access_level": "write",
                "channel_ids": [board_ch],
            })
        except SlackApiError as e:
            log.warning("canvases.access.set failed: %s", e.response.get("error"))
        url = None
        try:
            info = client.files_info(file=canvas_id)
            url = info["file"].get("permalink")
        except SlackApiError:
            pass
        if url:
            store.set_meta("canvas_url", url)
            client.chat_postMessage(
                channel=board_ch,
                text=f"🐝 The CoreHive Board is live: {url}",
                unfurl_links=True,
            )
    return canvas_id


def update_board(client):
    canvas_id = ensure_board(client)
    if not canvas_id:
        return
    try:
        client.api_call("canvases.edit", json={
            "canvas_id": canvas_id,
            "changes": [{
                "operation": "replace",
                "document_content": {"type": "markdown", "markdown": _board_markdown()},
            }],
        })
        log.info("canvas board updated")
    except SlackApiError as e:
        log.warning("canvases.edit failed (%s) — recreating board",
                    e.response.get("error"))
        store.set_meta("canvas_id", "")
        try:
            ensure_board(client)
        except Exception:  # noqa: BLE001
            pass


def board_url():
    return store.get_meta("canvas_url")

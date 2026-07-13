"""Block Kit builders. Plain, everyday English — volunteers are not techies.
Every claim that came from workspace search links the Slack message it came
from — no unsourced "trust me"."""


def _section(text):
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def _context(text):
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}


def match_found_blocks(match, weather=None):
    c = match["candidate"]
    who = c.get("author") or "someone"
    blocks = [
        _section("🐝 *Good news — someone can help with this!*"),
        _section(
            f">{c['content'][:280]}\n"
            f"— *{who}* · <{c['permalink']}|open their message>"
        ),
        _context(f"How sure am I? *{match['confidence']}*. {match['reason']}"),
    ]
    if weather and weather.get("alerts"):
        a = weather["alerts"][0]
        blocks.append(_context(
            f"🌩️ Heads up for the area ({weather['source']}): "
            f"*{a.get('event')}* in {weather['state']} — "
            f"{(a.get('headline') or '')[:140]}"
        ))
    blocks.append(_context("Reply here to sort out the details. "
                           "The board has been updated too."))
    return blocks


def offer_side_blocks(need_text, need_permalink):
    return [
        _section("🐝 *Someone needs what you offered here*"),
        _section(f">{need_text[:280]}\n— <{need_permalink}|open their request>"),
        _context("If you can still help, reply in their thread."),
    ]


def no_match_blocks(classification, escalation_seconds=None):
    what = classification.get("resource_type") or "this"
    blocks = [_section(
        f"🐝 Got it — I'm looking for someone who can help with *{what}*. "
        f"Nothing yet, but I'll keep watching every channel."
    )]
    if classification.get("urgency") == "high" and escalation_seconds:
        blocks.append(_context(
            f"⚡ This looks urgent. If nobody comes forward in about "
            f"{escalation_seconds} seconds, I'll alert the team."
        ))
    return blocks


def escalation_blocks(item):
    what = item.get("resource_type") or (item.get("text") or "")[:80]
    loc = f" in *{item['location']}*" if item.get("location") else ""
    link = (f"<{item['permalink']}|Open the original message>"
            if item.get("permalink") else "See the original message")
    return [
        _section(f"🚨 *Urgent and still unanswered:* *{what}*{loc}"),
        _section(f"Nobody in the workspace has offered this yet. {link}."),
        _context("🐝 Someone from the team should pick this up now."),
    ]


def funding_summary_blocks(funder_name, cause, history, discovery,
                           source_permalink=None):
    """Funder check: what WE already know (Slack history) + outside facts."""
    title = funder_name or cause or "funding lead"
    blocks = [_section(f"🐝 *Funder check: {title}*")]

    if history:
        lines = [
            f"• <{h['permalink']}|{(h['content'][:90] or 'message')}…> — _{h['author'] or 'a teammate'}_"
            for h in history[:4] if h.get("permalink")
        ]
        blocks.append(_section(
            "*⚠️ Wait — we already talked about this funder. "
            "Read these first so we don't double up:*\n" + "\n".join(lines)
        ))
    else:
        blocks.append(_context(
            "This funder is new to us — I found no past messages about them "
            "anywhere in the workspace."
        ))

    grants = (discovery or {}).get("grants", [])
    if grants:
        lines = [
            f"• <{g['url']}|{g['title'][:90]}> — {g.get('agency') or 'n/a'}"
            + (f" · apply by {g['close_date']}" if g.get("close_date") else "")
            for g in grants[:4]
        ]
        blocks.append(_section("*Open grants that might fit (Grants.gov):*\n"
                               + "\n".join(lines)))

    foundations = (discovery or {}).get("foundations", [])
    if foundations:
        lines = [
            f"• <{f['url']}|{f['name']}> — {f.get('city') or ''} {f.get('state') or ''}"
            for f in foundations[:4] if f.get("url")
        ]
        if lines:
            blocks.append(_section(
                "*Foundations with this name (public records, ProPublica):*\n"
                + "\n".join(lines)
            ))

    if source_permalink:
        blocks.append(_context(f"Started by <{source_permalink}|this message>."))
    blocks.append(_context("🐝 Outside data comes through the CoreHive MCP "
                           "server · our own history via Slack Real-Time Search."))
    return blocks


def outreach_draft_blocks(funder_name, draft_text):
    return [
        _section(f"✍️ *Draft email for {funder_name}*"),
        _section(f">>> {draft_text[:1500]}"),
        {
            "type": "actions",
            "block_id": "outreach_actions",
            "elements": [{
                "type": "button",
                "style": "primary",
                "action_id": "open_email_modal",
                "text": {"type": "plain_text", "text": "✉️ Review & send email"},
                "value": "outreach",
            }],
        },
        _context("It goes to *one person only*, and only when *you* click "
                 "Send after checking it. CoreHive never sends anything on "
                 "its own, and there is no bulk sending."),
    ]

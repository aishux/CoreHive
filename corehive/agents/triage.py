"""Triage agent — classify a raw Slack message into a structured intent.

One LLM call with a forced JSON schema. Falls back to a keyword heuristic if
the LLM is unavailable so the app still runs end to end without an API key.
"""

import logging
import re

from corehive import llm

log = logging.getLogger("corehive.triage")

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": ["need", "offer", "funding_lead", "status_update", "noise"],
        },
        "resource_type": {
            "type": "string",
            "description": "Short noun phrase for the resource, e.g. 'insulin', "
                           "'folding cots', 'volunteer drivers'. Empty if n/a.",
        },
        "location": {
            "type": "string",
            "description": "Location mentioned, e.g. 'Springfield, IL'. Empty if none.",
        },
        "us_state": {
            "type": "string",
            "description": "Two-letter US state code if determinable, else empty.",
        },
        "urgency": {"type": "string", "enum": ["high", "normal"]},
        "funder_name": {
            "type": "string",
            "description": "Funder/foundation/grant program name if this is a "
                           "funding lead. Empty otherwise.",
        },
        "cause": {
            "type": "string",
            "description": "Cause keywords for grant search, e.g. "
                           "'emergency health disaster relief'. Empty if n/a.",
        },
        "summary": {"type": "string", "description": "One-line summary."},
    },
    "required": ["intent", "urgency", "summary"],
}

SYSTEM = """You are the triage agent for CoreHive, a Slack agent used by NGOs
and mutual-aid networks. Classify one Slack message into exactly one intent:

- need: someone is asking for a concrete resource, help, or supplies.
- offer: someone has a resource, skill, or supplies available to give/lend.
- funding_lead: mentions a funder, foundation, grant, donor, or fundraising
  opportunity (including past contact with one).
- status_update: progress report on an existing situation; no new ask/offer.
- noise: greetings, thanks, logistics chatter, jokes, anything else.

Rules:
- "Thank you" / celebration messages are noise, even if they mention resources.
- Questions about office logistics (printers, potlucks) are noise.
- A message recounting PAST contact with a funder is still funding_lead.
- urgency is "high" only for explicit urgency (URGENT, today, life-safety,
  running out) — otherwise "normal".
- Questions asking about OUR OWN records or status ("which funders have we
  contacted?", "what needs are still open?") are noise — they are questions
  for the assistant, not new items to track.
- Extract fields only when actually present; use empty strings otherwise.

Examples:
- "URGENT: we need insulin for a displaced family near Springfield IL"
  -> intent=need, resource_type=insulin, location=Springfield, IL,
     us_state=IL, urgency=high
- "Offering 20 folding cots stored in the church basement, Dayton OH"
  -> intent=offer, resource_type=folding cots, location=Dayton, OH, us_state=OH
- "We emailed the Hillman Family Foundation in April, never heard back"
  -> intent=funding_lead, funder_name=Hillman Family Foundation
- "Thanks everyone for the amazing food drive!!" -> intent=noise
- "Update: the family is in temporary housing as of last night"
  -> intent=status_update
"""

# Keyword fallback so the demo never dies if the LLM is unreachable.
_NEED_RE = re.compile(r"\b(need|needs|looking for|request|running out|asap|urgent)\b", re.I)
_OFFER_RE = re.compile(r"\b(offer|offering|available|can lend|can provide|donat|have extra|giving away)\b", re.I)
_FUND_RE = re.compile(r"\b(foundation|grant|funder|donor|funding|loi|990)\b", re.I)
_NOISE_RE = re.compile(r"\b(thanks|thank you|potluck|printer|congrats|awesome|great work)\b", re.I)


def _heuristic(text):
    intent = "noise"
    if _FUND_RE.search(text):
        intent = "funding_lead"
    elif _NOISE_RE.search(text) and not _NEED_RE.search(text):
        intent = "noise"
    elif _OFFER_RE.search(text):
        intent = "offer"
    elif _NEED_RE.search(text):
        intent = "need"
    urgency = "high" if re.search(r"\burgent|asap|emergency\b", text, re.I) else "normal"
    return {
        "intent": intent,
        "resource_type": "",
        "location": "",
        "us_state": "",
        "urgency": urgency,
        "funder_name": "",
        "cause": "",
        "summary": text[:120],
        "_classifier": "heuristic-fallback",
    }


def classify(text, channel_name="", author=""):
    """Returns the structured classification dict for one message."""
    user_text = (
        f"Channel: #{channel_name}\nAuthor: {author}\nMessage:\n{text}"
    )
    try:
        result = llm.structured(SYSTEM, user_text, TRIAGE_SCHEMA,
                                tool_name="submit_classification")
        result.setdefault("resource_type", "")
        result.setdefault("location", "")
        result.setdefault("us_state", "")
        result.setdefault("funder_name", "")
        result.setdefault("cause", "")
        result["_classifier"] = "llm"
        return result
    except llm.LLMUnavailable:
        log.warning("LLM unavailable — using heuristic triage")
        return _heuristic(text)

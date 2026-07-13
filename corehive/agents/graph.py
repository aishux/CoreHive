"""The CoreHive agent graph.

One pipeline, four nodes, two products:

    incoming message
          |
       [Triage]  --- LLM classification -> need/offer/funding_lead/noise
          |
     +----+-------------------+
     |  need/offer        funding_lead
     |    |                   |
     | [Matching] RTS      [Matching] RTS       <- SAME search_workspace()
     |  find counterpart    find prior contact
     |    |                   |
     | [Discovery] MCP     [Discovery] MCP      <- SAME MCP server
     |  weather context     grants + foundations
     |    |                   |
     +--[Synthesis]---------[Synthesis]
        thread replies       cited summary
        canvas board         canvas pipeline
        escalation           outreach draft (human-gated)

The nodes are explicit functions run by this orchestrator, so every hop is
loggable and debuggable — the graph IS the architecture diagram.
"""

import logging

from corehive.agents import discovery, matching, synthesis, triage
from corehive.slack import util

log = logging.getLogger("corehive.graph")


def run_pipeline(client, text, channel_id=None, message_ts=None,
                 channel_name="", author="", action_token=None,
                 forced_intent=None):
    """Run one message through the full graph. Returns a result summary dict."""
    state = {"text": text, "channel_id": channel_id, "message_ts": message_ts,
             "action_token": action_token}

    # -- Node 1: Triage --------------------------------------------------
    cls = triage.classify(text, channel_name=channel_name, author=author)
    if forced_intent:  # slash-command override: /corehive need ... etc.
        cls["intent"] = forced_intent
    state["classification"] = cls
    log.info("triage: intent=%s resource=%r location=%r urgency=%s (%s)",
             cls["intent"], cls.get("resource_type"), cls.get("location"),
             cls.get("urgency"), cls.get("_classifier"))

    if cls["intent"] in ("noise", "status_update"):
        return {"intent": cls["intent"], "acted": False}

    if channel_id and message_ts:
        state["permalink"] = util.get_permalink(client, channel_id, message_ts)
    else:
        state["permalink"] = None

    # -- Crisis path ------------------------------------------------------
    if cls["intent"] in ("need", "offer"):
        # Node 2: Matching (shared RTS engine) — find the counterpart
        state["match"] = matching.match_crisis(
            client, cls, text, action_token=action_token, exclude_ts=message_ts)
        # Node 3: Discovery (MCP) — external crisis context for located needs
        state["weather"] = None
        if cls["intent"] == "need" and cls.get("us_state"):
            state["weather"] = discovery.discover_crisis_context(cls["us_state"])
        # Node 4: Synthesis
        item_id = synthesis.handle_crisis(client, state)
        return {"intent": cls["intent"], "acted": True, "item_id": item_id,
                "matched": bool(state["match"])}

    # -- Funding path -----------------------------------------------------
    # Without a concrete funder NAME, a funding search makes sense only when
    # explicitly requested (/corehive find-funders). A passive "which funders
    # have we contacted?" question must NOT trigger a junk grant dump.
    if not cls.get("funder_name") and forced_intent != "funding_lead":
        log.info("funding_lead without a funder name — skipping (ask via "
                 "/corehive find-funders or @CoreHive for questions)")
        return {"intent": "funding_lead", "acted": False}
    if not cls.get("cause") and not cls.get("funder_name"):
        cls["cause"] = text[:100]  # raw `/corehive find-funders <cause>` text
    # Node 2: Matching (SAME shared RTS engine) — institutional memory check
    state["history"] = []
    if cls.get("funder_name"):
        state["history"] = matching.match_funder_history(
            client, cls["funder_name"], action_token=action_token,
            exclude_ts=message_ts)
    # Node 3: Discovery (MCP) — Grants.gov + ProPublica
    state["discovery"] = discovery.discover_funding(
        cause=cls.get("cause"), funder_name=cls.get("funder_name"))
    # Node 4: Synthesis
    item_id = synthesis.handle_funding(client, state)
    return {"intent": "funding_lead", "acted": True, "item_id": item_id,
            "prior_contact": bool(state["history"])}

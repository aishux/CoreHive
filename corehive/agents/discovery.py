"""Discovery agent — external context via the CoreHive MCP server.

One node, different data source depending on what Triage said:
  - funding_lead / find-funders  -> Grants.gov + ProPublica Nonprofit Explorer
  - need with a US state         -> National Weather Service active alerts
"""

import logging

from corehive import mcp_client

log = logging.getLogger("corehive.discovery")


def discover_funding(cause="", funder_name=""):
    """Grant opportunities + foundation lookups for a cause or named funder.

    Grants.gov is keyword search — feeding it a funder NAME returns junk
    (e.g. random NSF grants for "Hillman"), so grants are only searched when
    there is an actual cause. A named funder gets a ProPublica lookup instead.
    """
    out = {"grants": [], "foundations": [], "errors": []}

    if cause:
        grants = mcp_client.call_tool("search_grants", {"keyword": cause, "rows": 5})
        if "error" in grants:
            out["errors"].append(f"Grants.gov: {grants['error']}")
        else:
            out["grants"] = grants.get("results", [])

    query = funder_name or cause
    if query:
        orgs = mcp_client.call_tool("search_foundations", {"query": query, "limit": 5})
        if "error" in orgs:
            out["errors"].append(f"ProPublica: {orgs['error']}")
        else:
            out["foundations"] = orgs.get("results", [])

    log.info("discovery(funding): %d grants, %d foundations",
             len(out["grants"]), len(out["foundations"]))
    return out


def discover_crisis_context(us_state):
    """Active weather alerts near a need's location (crisis context)."""
    if not us_state:
        return None
    alerts = mcp_client.call_tool("get_weather_alerts", {"state": us_state})
    if "error" in alerts:
        log.warning("discovery(crisis) failed: %s", alerts["error"])
        return None
    return alerts

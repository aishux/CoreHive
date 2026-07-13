"""CoreHive MCP server — exposes external public-data tools over MCP.

Runs as its own process (streamable HTTP on localhost). The CoreHive agent
connects to it as an MCP client; this is the "MCP server integration" leg of
the hackathon's required technologies.

Tools:
  - search_grants(keyword)         -> open opportunities from Grants.gov
  - search_foundations(query)      -> nonprofits/foundations from ProPublica
  - get_weather_alerts(state)      -> active NWS alerts for crisis context

All three APIs are public and need no API key.

Run:  python mcp_server/server.py
"""

import os
import sys

import requests
from mcp.server.fastmcp import FastMCP

# Allow `from corehive import config` when run as a script from repo root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from corehive import config  # noqa: E402

mcp = FastMCP(
    "corehive-data",
    host="127.0.0.1",
    port=config.MCP_SERVER_PORT,
)

UA = {"User-Agent": "CoreHive Slack agent (hackathon demo)"}


@mcp.tool()
def search_grants(keyword: str, rows: int = 5) -> dict:
    """Search Grants.gov for OPEN federal grant opportunities matching a keyword.

    Args:
        keyword: cause / topic keywords, e.g. "emergency health disaster relief"
        rows: max number of opportunities to return (default 5)
    """
    resp = requests.post(
        config.GRANTS_GOV_SEARCH_URL,
        json={
            "keyword": keyword,
            "oppStatuses": "posted",
            "rows": rows,
            "startRecordNum": 0,
        },
        headers=UA,
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json().get("data", {})
    hits = data.get("oppHits", []) or []
    results = []
    for h in hits[:rows]:
        opp_id = h.get("id")
        results.append({
            "title": h.get("title"),
            "opportunity_number": h.get("number"),
            "agency": h.get("agencyName") or h.get("agency"),
            "open_date": h.get("openDate"),
            "close_date": h.get("closeDate"),
            "url": f"https://www.grants.gov/search-results-detail/{opp_id}"
            if opp_id else "https://www.grants.gov/search-grants",
        })
    return {"source": "Grants.gov", "keyword": keyword,
            "total_hits": data.get("hitCount", len(results)), "results": results}


@mcp.tool()
def search_foundations(query: str, limit: int = 5) -> dict:
    """Search ProPublica Nonprofit Explorer for foundations/nonprofits by name
    or cause keyword. Useful for checking whether a funder exists and seeing
    its public 990 filings.

    Args:
        query: foundation name or cause keyword, e.g. "Hillman Foundation"
        limit: max results (default 5)
    """
    resp = requests.get(
        f"{config.PROPUBLICA_BASE_URL}/search.json",
        params={"q": query},
        headers=UA,
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    results = []
    for org in (data.get("organizations") or [])[:limit]:
        ein = org.get("ein")
        results.append({
            "name": org.get("name"),
            "ein": ein,
            "city": org.get("city"),
            "state": org.get("state"),
            "ntee_code": org.get("ntee_code"),
            "url": f"https://projects.propublica.org/nonprofits/organizations/{ein}"
            if ein else None,
        })
    return {"source": "ProPublica Nonprofit Explorer", "query": query,
            "total_results": data.get("total_results", len(results)),
            "results": results}


@mcp.tool()
def get_weather_alerts(state: str, limit: int = 5) -> dict:
    """Get active National Weather Service alerts for a US state — crisis
    context for needs that carry a location.

    Args:
        state: two-letter US state code, e.g. "IL"
        limit: max alerts to return (default 5)
    """
    resp = requests.get(
        f"{config.NWS_BASE_URL}/alerts/active",
        params={"area": state.upper()},
        headers={**UA, "Accept": "application/geo+json"},
        timeout=20,
    )
    resp.raise_for_status()
    features = resp.json().get("features", []) or []
    alerts = []
    for f in features[:limit]:
        p = f.get("properties", {})
        alerts.append({
            "event": p.get("event"),
            "severity": p.get("severity"),
            "headline": p.get("headline"),
            "area": p.get("areaDesc"),
            "expires": p.get("expires"),
        })
    return {"source": "National Weather Service", "state": state.upper(),
            "active_alert_count": len(features), "alerts": alerts}


if __name__ == "__main__":
    print(f"CoreHive MCP server on http://127.0.0.1:{config.MCP_SERVER_PORT}/mcp")
    mcp.run(transport="streamable-http")

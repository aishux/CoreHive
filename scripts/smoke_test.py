"""Pre-flight check — run this before the demo to verify every moving part.

    python scripts/smoke_test.py

Checks: env vars, Slack auth + scopes, channels exist, MCP server + all three
external APIs, and Gemini access. Green ticks all the way down = demo-safe.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from corehive import config

OK, FAIL, WARN = "✅", "❌", "⚠️ "
failures = 0


def check(label, fn, warn_only=False):
    global failures
    try:
        detail = fn()
        print(f"{OK} {label}" + (f" — {detail}" if detail else ""))
    except Exception as e:  # noqa: BLE001
        mark = WARN if warn_only else FAIL
        print(f"{mark} {label} — {e}")
        if not warn_only:
            failures += 1


def slack_auth():
    from slack_sdk import WebClient
    client = WebClient(token=config.SLACK_BOT_TOKEN)
    resp = client.auth_test()
    return f"bot {resp['user']} in team {resp.get('team')}"


def slack_channels():
    from slack_sdk import WebClient
    client = WebClient(token=config.SLACK_BOT_TOKEN)
    names = set()
    cursor = None
    while True:
        resp = client.conversations_list(types="public_channel", limit=200, cursor=cursor)
        names |= {c["name"] for c in resp["channels"]}
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    wanted = {config.FUNDRAISING_CHANNEL, config.COORDINATOR_CHANNEL,
              config.BOARD_CHANNEL, "help-needed", "help-available"}
    missing = wanted - names
    if missing:
        raise RuntimeError(f"missing channels: {', '.join('#' + m for m in sorted(missing))}")
    return f"all {len(wanted)} demo channels exist"


def rts_user_search():
    if not config.SLACK_USER_TOKEN:
        raise RuntimeError("SLACK_USER_TOKEN not set — passive matching won't "
                           "work (see SETUP_GUIDE step 2)")
    from slack_sdk import WebClient
    client = WebClient(token=config.SLACK_USER_TOKEN)
    resp = client.api_call("assistant.search.context", json={
        "query": "insulin", "limit": 5,
        "channel_types": ["public_channel"], "content_types": ["messages"],
        "include_bots": True,
    })
    n = len((resp.get("results") or {}).get("messages", []))
    return f"user-token search OK, {n} hit(s) for 'insulin'"


def mcp_server():
    from corehive import mcp_client
    res = mcp_client.call_tool("get_weather_alerts", {"state": "IL", "limit": 1})
    if "error" in res:
        raise RuntimeError(res["error"])
    return f"NWS alerts for IL: {res.get('active_alert_count')}"


def grants_gov():
    from corehive import mcp_client
    res = mcp_client.call_tool("search_grants", {"keyword": "health", "rows": 1})
    if "error" in res:
        raise RuntimeError(res["error"])
    return f"{res.get('total_hits')} open opportunities for 'health'"


def propublica():
    from corehive import mcp_client
    res = mcp_client.call_tool("search_foundations", {"query": "community foundation", "limit": 1})
    if "error" in res:
        raise RuntimeError(res["error"])
    return f"{res.get('total_results')} orgs for 'community foundation'"


def gemini_llm():
    from corehive import llm
    result = llm.structured(
        "Classify sentiment.", "I love this!",
        {"type": "object", "properties": {"sentiment": {"type": "string"}},
         "required": ["sentiment"]},
    )
    return f"model answered: {result.get('sentiment')}"


print("CoreHive pre-flight check\n" + "=" * 40)
check("SLACK_BOT_TOKEN set", lambda: None if config.SLACK_BOT_TOKEN.startswith("xoxb-") else (_ for _ in ()).throw(RuntimeError("must start with xoxb-")))
check("SLACK_APP_TOKEN set", lambda: None if config.SLACK_APP_TOKEN.startswith("xapp-") else (_ for _ in ()).throw(RuntimeError("must start with xapp-")))
check("Slack auth", slack_auth)
check("Demo channels exist", slack_channels)
check("Real-Time Search via user token", rts_user_search)
check("MCP server reachable (start it: python mcp_server/server.py)", mcp_server)
check("Grants.gov via MCP", grants_gov)
check("ProPublica via MCP", propublica)
check("Gemini works (Vertex AI or API key)", gemini_llm, warn_only=True)

print("=" * 40)
if failures:
    print(f"{FAIL} {failures} check(s) failed — fix them before recording the demo.")
    sys.exit(1)
print(f"{OK} All critical checks passed. You're demo-ready. 🐝")

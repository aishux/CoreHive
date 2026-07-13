"""CoreHive — Slack agent for NGOs & mutual-aid networks.

Run the MCP server first (separate terminal):
    python mcp_server/server.py
Then this app:
    python app.py
"""

import logging
import sys

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from corehive import config
from corehive.slack import listeners

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
log = logging.getLogger("corehive")


def main():
    if not config.SLACK_BOT_TOKEN or not config.SLACK_APP_TOKEN:
        sys.exit("Missing SLACK_BOT_TOKEN / SLACK_APP_TOKEN — copy .env.example "
                 "to .env and fill it in (see SETUP_GUIDE.md step 5).")
    if not config.SLACK_USER_TOKEN:
        log.warning("SLACK_USER_TOKEN not set — workspace search will only "
                    "work for @mentions/DMs (action_token flow), NOT for "
                    "passive channel messages. See SETUP_GUIDE step 2.")
    if not config.llm_configured():
        log.warning("No Gemini config (GOOGLE_CLOUD_PROJECT or GEMINI_API_KEY)"
                    " — falling back to keyword triage. Matching quality will "
                    "be much worse.")

    app = App(token=config.SLACK_BOT_TOKEN)

    auth = app.client.auth_test()
    listeners.BOT_USER_ID["id"] = auth["user_id"]
    log.info("connected as %s (%s) in team %s",
             auth.get("user"), auth["user_id"], auth.get("team"))

    listeners.register(app)

    # Friendly heads-up if the MCP server isn't running yet
    from corehive import mcp_client
    ping = mcp_client.call_tool("get_weather_alerts", {"state": "IL", "limit": 1})
    if "error" in ping:
        log.warning("MCP server not reachable at %s — start it with "
                    "`python mcp_server/server.py` (discovery features will "
                    "degrade gracefully until then)", config.MCP_SERVER_URL)
    else:
        log.info("MCP server OK at %s", config.MCP_SERVER_URL)

    log.info("🐝 CoreHive is up. Post a message in a channel I'm in, or try "
             "/corehive help")
    SocketModeHandler(app, config.SLACK_APP_TOKEN).start()


if __name__ == "__main__":
    main()

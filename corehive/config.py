"""Central configuration. Everything comes from .env / environment variables."""

import os

from dotenv import load_dotenv

load_dotenv()

# macOS python.org installs ship without system root certificates, which
# breaks every stdlib HTTPS call (Slack SDK, Socket Mode). Point Python's SSL
# machinery at certifi's bundle unless the environment already provides one.
try:
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:
    pass

SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "")
# User token (xoxp-…) with search:read.public — lets the Real-Time Search API
# run WITHOUT an action_token, so passive (non-@mention) messages can be
# matched. Bot-token search only works for @mentions/DMs (action_token flow).
SLACK_USER_TOKEN = os.environ.get("SLACK_USER_TOKEN", "")

# Gemini — via Vertex AI (preferred: set the project) or a Gemini API key
GOOGLE_CLOUD_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
GOOGLE_CLOUD_LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TRIAGE_MODEL = os.environ.get("TRIAGE_MODEL", "gemini-2.5-flash")
SYNTH_MODEL = os.environ.get("SYNTH_MODEL", "gemini-2.5-flash")


def llm_configured():
    return bool(GOOGLE_CLOUD_PROJECT or GEMINI_API_KEY)

MCP_SERVER_URL = os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:8765/mcp")
MCP_SERVER_PORT = int(os.environ.get("MCP_SERVER_PORT", "8765"))

NEEDS_CHANNEL = os.environ.get("NEEDS_CHANNEL", "help-needed")
OFFERS_CHANNEL = os.environ.get("OFFERS_CHANNEL", "help-available")
FUNDRAISING_CHANNEL = os.environ.get("FUNDRAISING_CHANNEL", "fundraising")
COORDINATOR_CHANNEL = os.environ.get("COORDINATOR_CHANNEL", "urgent-alerts")
BOARD_CHANNEL = os.environ.get("BOARD_CHANNEL", "board")

# Outgoing email (optional). With Gmail: SMTP_HOST=smtp.gmail.com, port 587,
# SMTP_USER=you@gmail.com, SMTP_PASS=an app password (needs 2-step verification).
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "")


def email_configured():
    return bool(SMTP_HOST and SMTP_USER and SMTP_PASS)

# Who we are — used to personalize outreach email drafts
ORG_NAME = os.environ.get("ORG_NAME", "our community aid group")
ORG_MISSION = os.environ.get(
    "ORG_MISSION",
    "we connect neighbors who need help with neighbors who can help — food, "
    "shelter supplies, and emergency medical needs for displaced families",
)

ESCALATION_WINDOW_SECONDS = int(os.environ.get("ESCALATION_WINDOW_SECONDS", "90"))
DB_PATH = os.environ.get("DB_PATH", "corehive.db")

GRANTS_GOV_SEARCH_URL = os.environ.get(
    "GRANTS_GOV_SEARCH_URL", "https://api.grants.gov/v1/api/search2"
)
PROPUBLICA_BASE_URL = os.environ.get(
    "PROPUBLICA_BASE_URL", "https://projects.propublica.org/nonprofits/api/v2"
)
NWS_BASE_URL = os.environ.get("NWS_BASE_URL", "https://api.weather.gov")

"""CoreHive web app — live KPI dashboard + admin + Gemini Live voice agent.

Run (third terminal):  python web/server.py   ->  http://localhost:5001
First login: username `admin`, password from ADMIN_PASSWORD in .env
(default `corehive-admin`). Admin creates member accounts; members log in
with their slack username + password.
"""

import logging
import os
import sys
import threading
import time
from functools import wraps

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import (Flask, jsonify, redirect, render_template, request,
                   session, url_for)
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from corehive import config, store
from corehive.agents import matching
from corehive.slack import listeners as agent_qna
from corehive.slack import util
from web import db

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("corehive.web")

app = Flask(__name__)
app.secret_key = os.environ.get("WEB_SECRET_KEY", os.urandom(24))
slack = WebClient(token=config.SLACK_BOT_TOKEN)

# Create login accounts at import time so they exist under gunicorn on
# Cloud Run (where __main__ never runs).
try:
    db.ensure_seed_users()
except Exception as e:  # noqa: BLE001
    log.warning("ensure_seed_users failed: %s", e)

VOICE_MODEL = os.environ.get(
    "VOICE_MODEL", "gemini-2.5-flash-native-audio-preview-09-2025")


# ------------------------------------------------------------------ auth

def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if "user_id" not in session or not session.get("is_admin"):
            return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        user = db.authenticate(request.form.get("username", ""),
                               request.form.get("password", ""))
        if user:
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["slack_username"] = user["slack_username"]
            session["is_admin"] = bool(user["is_admin"])
            return redirect(url_for("index"))
        error = "Wrong username or password."
    return render_template("login.html", error=error)


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/password", methods=["GET", "POST"])
@login_required
def password():
    msg = None
    if request.method == "POST":
        new = request.form.get("password", "")
        if len(new) < 4:
            msg = "Password must be at least 4 characters."
        else:
            db.set_password(session["user_id"], new)
            msg = "Password changed."
    return render_template("password.html", msg=msg)


# ------------------------------------------------------------------ admin

@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    msg = None
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "add":
                db.add_user(request.form["name"], request.form.get("email", ""),
                            request.form.get("phone", ""),
                            request.form["slack_username"],
                            request.form["password"])
                msg = f"Added {request.form['name']}."
            elif action == "reset":
                db.set_password(int(request.form["user_id"]),
                                request.form["password"])
                msg = "Password reset."
            elif action == "delete":
                db.delete_user(int(request.form["user_id"]))
                msg = "Member removed."
        except Exception as e:  # noqa: BLE001 - show the reason in the UI
            msg = f"Error: {e}"
    return render_template("admin.html", users=db.list_users(), msg=msg)


# ------------------------------------------------------------------ pages

@app.get("/")
@login_required
def index():
    return render_template(
        "dashboard.html",
        name=session["name"], is_admin=session.get("is_admin"),
        gemini_key=config.GEMINI_API_KEY, voice_model=VOICE_MODEL,
        org_name=config.ORG_NAME,
    )


# ------------------------------------------------------------------ APIs

@app.get("/api/stats")
@login_required
def api_stats():
    items = store.list_items(limit=500)
    needs = [i for i in items if i["kind"] == "need"]
    offers = [i for i in items if i["kind"] == "offer"]
    funders = [i for i in items if i["kind"] == "funding_lead"]
    matched = [i for i in items if i["status"] == "matched"]
    kpis = {
        "open_needs": sum(1 for i in needs if i["status"] == "open"),
        "urgent_unresolved": sum(1 for i in needs if i["status"] in
                                 ("open", "escalated") and i.get("urgency") == "high"),
        "matches_made": len(matched),
        "match_rate": round(100 * len(matched) / len(needs)) if needs else 0,
        "offers_on_hand": sum(1 for i in offers if i["status"] == "open"),
        "funders_tracked": len(funders),
        "double_contact_saves": sum(1 for i in funders
                                    if i["status"] == "prior_contact"),
        "escalations": sum(1 for i in items if i["status"] == "escalated"),
    }
    feed = [{
        "kind": i["kind"], "status": i["status"],
        "what": i.get("resource_type") or i.get("funder_name")
                or (i.get("text") or "")[:50],
        "location": i.get("location"), "urgency": i.get("urgency"),
        "permalink": i.get("permalink"),
        "ago_minutes": int((time.time() - (i.get("created_at") or 0)) / 60),
    } for i in items[:12]]
    return jsonify({"kpis": kpis, "feed": feed})


@app.post("/api/agent/search")
@login_required
def api_agent_search():
    """Tool endpoint for the live voice agent: search Slack + the store."""
    query = (request.get_json(silent=True) or {}).get("query", "").strip()
    if not query:
        return jsonify({"error": "empty query"}), 400
    hits = matching.search_workspace(slack, query, limit=6)
    tracked = [{
        "kind": i["kind"], "status": i["status"],
        "what": i.get("resource_type") or i.get("funder_name"),
        "location": i.get("location"), "permalink": i.get("permalink"),
    } for i in store.list_items(limit=30)
        if query.lower().split()[0] in
        f"{i.get('resource_type')} {i.get('funder_name')} {i.get('text')}".lower()]
    return jsonify({
        "workspace_messages": [{
            "author": h["author"], "text": h["content"][:250],
            "permalink": h["permalink"]} for h in hits],
        "tracked_items": tracked[:6],
    })


@app.post("/api/agent/dm")
@login_required
def api_agent_dm():
    """Tool endpoint: DM the logged-in user a link to an exact Slack message."""
    data = request.get_json(silent=True) or {}
    permalink = data.get("permalink", "")
    note = data.get("note", "Here is the message you asked about.")
    if not permalink.startswith("https://"):
        return jsonify({"ok": False, "error": "invalid permalink"}), 400
    slack_user_id = _find_slack_user(session["slack_username"])
    if not slack_user_id:
        return jsonify({"ok": False,
                        "error": f"Slack user '{session['slack_username']}' "
                                 f"not found — check the username the admin "
                                 f"saved for this account."}), 404
    try:
        conv = slack.conversations_open(users=slack_user_id)
        slack.chat_postMessage(
            channel=conv["channel"]["id"],
            text=f"🐝 🎙️ From your voice session: {note}\n{permalink}",
            unfurl_links=True)
        return jsonify({"ok": True, "message": "DM sent."})
    except SlackApiError as e:
        return jsonify({"ok": False, "error": e.response.get("error")}), 500


@app.post("/api/agent/post")
@login_required
def api_agent_post():
    """Tool endpoint: post a need/offer to the help channels on behalf of the
    logged-in user, then run it through the full agent pipeline (matching,
    board, escalation) exactly like a typed Slack message."""
    data = request.get_json(silent=True) or {}
    kind = data.get("kind", "").strip().lower()
    text = (data.get("text") or "").strip()
    if kind not in ("need", "offer") or not text:
        return jsonify({"ok": False,
                        "error": "kind must be 'need' or 'offer', with text"}), 400
    if len(text) > 500:
        return jsonify({"ok": False, "error": "keep it under 500 characters"}), 400

    channel_name = (config.NEEDS_CHANNEL if kind == "need"
                    else config.OFFERS_CHANNEL)
    channel_id = util.resolve_channel(slack, channel_name)
    if not channel_id:
        return jsonify({"ok": False,
                        "error": f"channel #{channel_name} not found"}), 500
    util.ensure_in_channel(slack, channel_id)
    try:
        anchor = slack.chat_postMessage(
            channel=channel_id, text=text,
            username=f"{session['name']} (via voice agent)",
            icon_emoji=":studio_microphone:")
    except SlackApiError as e:
        return jsonify({"ok": False, "error": e.response.get("error")}), 500
    permalink = util.get_permalink(slack, channel_id, anchor["ts"])
    author = session.get("slack_username", "web")  # session isn't thread-safe

    def _run():
        from corehive.agents import graph
        try:
            graph.run_pipeline(slack, text, channel_id=channel_id,
                               message_ts=anchor["ts"],
                               channel_name=channel_name,
                               author=author, forced_intent=kind)
        except Exception:  # noqa: BLE001
            log.exception("voice-posted pipeline failed")
    threading.Thread(target=_run, daemon=True).start()

    return jsonify({"ok": True, "channel": f"#{channel_name}",
                    "permalink": permalink,
                    "message": f"Posted to #{channel_name}. CoreHive is now "
                               f"searching for matches; replies will appear "
                               f"in that thread."})


@app.post("/api/agent/ask")
@login_required
def api_agent_ask():
    """Text fallback: same cited Q&A the Slack assistant pane uses."""
    question = (request.get_json(silent=True) or {}).get("question", "").strip()
    if not question:
        return jsonify({"error": "empty question"}), 400
    answer = agent_qna.answer_question(slack, question)
    return jsonify({"answer": answer})


_user_cache = {}


def _find_slack_user(username):
    username = username.lower().lstrip("@")
    if username in _user_cache:
        return _user_cache[username]
    cursor = None
    while True:
        resp = slack.users_list(limit=200, cursor=cursor)
        for m in resp["members"]:
            names = {m.get("name", "").lower(),
                     m.get("profile", {}).get("display_name", "").lower(),
                     m.get("profile", {}).get("real_name", "").lower()}
            if username in names:
                _user_cache[username] = m["id"]
                return m["id"]
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            return None


if __name__ == "__main__":
    if not config.SLACK_BOT_TOKEN:
        sys.exit("Fill in .env first (SLACK_BOT_TOKEN missing).")
    db.ensure_seed_users()
    if not config.GEMINI_API_KEY:
        print("⚠️  GEMINI_API_KEY not set — the live voice agent will be "
              "disabled (text chat still works). Get a free key at "
              "https://aistudio.google.com/apikey")
    print(f"🐝 CoreHive dashboard on http://localhost:{os.environ.get('WEB_PORT', '5001')}")
    app.run(host="127.0.0.1", port=int(os.environ.get("WEB_PORT", "5001")),
            debug=False)

"""User accounts for the CoreHive dashboard. Stored in the same SQLite file
as the agent's data (corehive.db), separate `users` table.

Admin creates all accounts (no signup). Login = slack username + password.
"""

import os
import sqlite3
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.security import check_password_hash, generate_password_hash

from corehive import config

_lock = threading.Lock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL,
    email          TEXT,
    phone          TEXT,
    slack_username TEXT UNIQUE NOT NULL,
    password_hash  TEXT NOT NULL,
    is_admin       INTEGER DEFAULT 0
);
"""


def _get_conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False,
                                timeout=10)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        _conn.commit()
    return _conn


def ensure_admin():
    """First run: create the admin account (username 'admin')."""
    with _lock:
        conn = _get_conn()
        row = conn.execute("SELECT id FROM users WHERE slack_username='admin'").fetchone()
        if not row:
            pw = os.environ.get("ADMIN_PASSWORD", "corehive-admin")
            conn.execute(
                "INSERT INTO users (name, email, slack_username, password_hash, is_admin)"
                " VALUES (?, ?, ?, ?, 1)",
                ("Admin", "", "admin", generate_password_hash(pw)),
            )
            conn.commit()
            return pw
    return None


def ensure_seed_users():
    """Create the admin account plus one demo member. Safe to call on every
    startup (including under gunicorn). The demo member's slack_username must
    match a real handle in the workspace so the voice agent can DM them."""
    pw = ensure_admin()
    demo_user = os.environ.get("DEMO_SLACK_USER", "aishu")
    demo_pass = os.environ.get("DEMO_PASSWORD", "corehive123")
    with _lock:
        row = _get_conn().execute(
            "SELECT id FROM users WHERE slack_username = ?", (demo_user,)
        ).fetchone()
    if not row:
        try:
            add_user("Demo Volunteer", "", "", demo_user, demo_pass)
        except Exception:  # noqa: BLE001 - duplicate/race is fine
            pass
    return pw


def add_user(name, email, phone, slack_username, password, is_admin=0):
    with _lock:
        conn = _get_conn()
        conn.execute(
            "INSERT INTO users (name, email, phone, slack_username, "
            "password_hash, is_admin) VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), email.strip(), phone.strip(),
             slack_username.strip().lstrip("@"),
             generate_password_hash(password), is_admin),
        )
        conn.commit()


def authenticate(slack_username, password):
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM users WHERE slack_username = ?",
            (slack_username.strip().lstrip("@"),),
        ).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        return dict(row)
    return None


def get_user(user_id):
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def list_users():
    with _lock:
        rows = _get_conn().execute(
            "SELECT id, name, email, phone, slack_username, is_admin "
            "FROM users ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def set_password(user_id, new_password):
    with _lock:
        conn = _get_conn()
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                     (generate_password_hash(new_password), user_id))
        conn.commit()


def delete_user(user_id):
    with _lock:
        conn = _get_conn()
        conn.execute("DELETE FROM users WHERE id = ? AND slack_username != 'admin'",
                     (user_id,))
        conn.commit()

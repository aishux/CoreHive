"""SQLite-backed store for needs, offers, funders, and app metadata.

Deliberately simple (one table + a key/value meta table). Keyed by item_id.
Thread-safe via a module-level lock; Bolt runs listeners on worker threads.
"""

import json
import sqlite3
import threading
import time
import uuid

from corehive import config

_lock = threading.Lock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id      TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,            -- need | offer | funding_lead
    status       TEXT NOT NULL,            -- open | matched | escalated | researching | contacted | prior_contact
    resource_type TEXT,
    location     TEXT,
    urgency      TEXT,                     -- high | normal
    funder_name  TEXT,
    text         TEXT,
    channel_id   TEXT,
    message_ts   TEXT,
    permalink    TEXT,
    matched_with TEXT,                     -- item_id or permalink of the counterpart
    extra        TEXT,                     -- JSON blob for anything else
    created_at   REAL
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def _get_conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        _conn.commit()
    return _conn


def add_item(kind, status="open", **fields):
    item_id = uuid.uuid4().hex[:12]
    extra = fields.pop("extra", None)
    row = {
        "item_id": item_id,
        "kind": kind,
        "status": status,
        "resource_type": fields.get("resource_type"),
        "location": fields.get("location"),
        "urgency": fields.get("urgency"),
        "funder_name": fields.get("funder_name"),
        "text": fields.get("text"),
        "channel_id": fields.get("channel_id"),
        "message_ts": fields.get("message_ts"),
        "permalink": fields.get("permalink"),
        "matched_with": fields.get("matched_with"),
        "extra": json.dumps(extra) if extra else None,
        "created_at": time.time(),
    }
    with _lock:
        conn = _get_conn()
        conn.execute(
            """INSERT INTO items (item_id, kind, status, resource_type, location,
               urgency, funder_name, text, channel_id, message_ts, permalink,
               matched_with, extra, created_at)
               VALUES (:item_id, :kind, :status, :resource_type, :location,
               :urgency, :funder_name, :text, :channel_id, :message_ts,
               :permalink, :matched_with, :extra, :created_at)""",
            row,
        )
        conn.commit()
    return item_id


def update_item(item_id, **fields):
    if not fields:
        return
    if "extra" in fields and fields["extra"] is not None:
        fields["extra"] = json.dumps(fields["extra"])
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    fields["item_id"] = item_id
    with _lock:
        conn = _get_conn()
        conn.execute(f"UPDATE items SET {sets} WHERE item_id = :item_id", fields)
        conn.commit()


def get_item(item_id):
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM items WHERE item_id = ?", (item_id,)
        ).fetchone()
    return dict(row) if row else None


def list_items(kind=None, status=None, limit=50):
    query = "SELECT * FROM items"
    clauses, params = [], []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _lock:
        rows = _get_conn().execute(query, params).fetchall()
    return [dict(r) for r in rows]


def find_by_message(channel_id, message_ts):
    """Is this Slack message already tracked as an item?"""
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM items WHERE channel_id = ? AND message_ts = ?",
            (channel_id, message_ts),
        ).fetchone()
    return dict(row) if row else None


def find_matched_with(permalink):
    """Find an item that was matched against this permalink (counterpart)."""
    if not permalink:
        return None
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM items WHERE matched_with = ?", (permalink,)
        ).fetchone()
    return dict(row) if row else None


def find_funder(funder_name):
    """Case-insensitive lookup of a funder already in the pipeline."""
    if not funder_name:
        return None
    with _lock:
        row = _get_conn().execute(
            "SELECT * FROM items WHERE kind = 'funding_lead' "
            "AND lower(funder_name) = lower(?) ORDER BY created_at DESC",
            (funder_name,),
        ).fetchone()
    return dict(row) if row else None


def set_meta(key, value):
    with _lock:
        conn = _get_conn()
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()


def get_meta(key):
    with _lock:
        row = _get_conn().execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else None

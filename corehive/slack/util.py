"""Small Slack helpers: channel lookup, joining, permalinks."""

import logging
import threading

from slack_sdk.errors import SlackApiError

log = logging.getLogger("corehive.slack")

_cache_lock = threading.Lock()
_channel_cache = {}  # name -> id


def resolve_channel(client, name):
    """Channel name (no '#') -> channel ID, cached."""
    name = name.lstrip("#")
    with _cache_lock:
        if name in _channel_cache:
            return _channel_cache[name]
    cursor = None
    while True:
        resp = client.conversations_list(
            types="public_channel", limit=200, cursor=cursor,
            exclude_archived=True,
        )
        for ch in resp["channels"]:
            with _cache_lock:
                _channel_cache[ch["name"]] = ch["id"]
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    with _cache_lock:
        return _channel_cache.get(name)


def ensure_in_channel(client, channel_id):
    """Join a public channel; harmless if already a member."""
    try:
        client.conversations_join(channel=channel_id)
    except SlackApiError as e:
        if e.response.get("error") not in ("already_in_channel", "method_not_supported_for_channel_type"):
            log.warning("could not join %s: %s", channel_id, e.response.get("error"))


def get_permalink(client, channel_id, message_ts):
    try:
        resp = client.chat_getPermalink(channel=channel_id, message_ts=message_ts)
        return resp.get("permalink")
    except SlackApiError as e:
        log.warning("permalink lookup failed: %s", e.response.get("error"))
        return None


def channel_name(client, channel_id):
    try:
        resp = client.conversations_info(channel=channel_id)
        return resp["channel"]["name"]
    except SlackApiError:
        return channel_id

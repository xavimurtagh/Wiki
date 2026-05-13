"""Consume the Wikimedia EventStreams `recentchange` feed.

The feed is a public SSE endpoint that emits every edit across every wiki in
real time. We filter to en-wiki, namespace 0, and the configured watchlist
before persisting. Network-bound; one process suffices for many MB/day of
events.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import sseclient

from .. import USER_AGENT
from ..store.models import EditRecord

STREAM_URL = "https://stream.wikimedia.org/v2/stream/recentchange"

log = logging.getLogger(__name__)


def _parse_event(payload: dict) -> EditRecord | None:
    """Normalize one recentchange event into an EditRecord.

    Returns None for events we don't store (categorize, log, non-edit types).
    """
    if payload.get("type") != "edit":
        return None
    if "revision" not in payload:
        return None
    rev = payload["revision"]
    new_len = payload.get("length", {}).get("new")
    old_len = payload.get("length", {}).get("old") or 0
    byte_delta = (new_len or 0) - old_len
    user = payload.get("user") or ""
    is_anon = bool(payload.get("bot")) is False and _is_ip_address(user)

    try:
        ts = datetime.fromtimestamp(payload["timestamp"], tz=UTC)
    except (KeyError, TypeError, ValueError):
        return None

    return EditRecord(
        rev_id=rev["new"],
        parent_rev_id=rev.get("old"),
        wiki=payload.get("wiki", ""),
        title=payload.get("title", ""),
        page_id=payload.get("id"),
        namespace=int(payload.get("namespace", 0)),
        timestamp=ts,
        editor=user,
        editor_is_anon=is_anon,
        editor_is_bot=bool(payload.get("bot", False)),
        is_minor=bool(payload.get("minor", False)),
        byte_delta=int(byte_delta),
        new_length=new_len,
        comment=payload.get("comment", "") or "",
    )


def _is_ip_address(s: str) -> bool:
    """Quick IPv4/IPv6 detection (anon edits use the IP as the username).

    Wikipedia uses the dotted-quad or colon-separated address as the literal
    username field for unregistered editors.
    """
    if not s:
        return False
    if ":" in s and any(c.isdigit() or c in "abcdef:" for c in s.lower()):
        return all(part == "" or _hex_ok(part) for part in s.split(":"))
    parts = s.split(".")
    if len(parts) != 4:
        return False
    return all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)


def _hex_ok(p: str) -> bool:
    if not p:
        return True
    try:
        int(p, 16)
        return True
    except ValueError:
        return False


def iter_events(
    wikis: set[str] | None = None,
    namespaces: set[int] | None = None,
    since_id: str | None = None,
    timeout: float = 60.0,
) -> Iterator[EditRecord]:
    """Yield filtered EditRecords from the live SSE stream.

    Reconnect logic is delegated to the caller (`run-stream` CLI applies
    exponential backoff). This generator is intentionally simple so it can
    be tested by feeding it a synthetic event source.
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "text/event-stream"}
    if since_id:
        headers["Last-Event-ID"] = since_id

    with httpx.stream(
        "GET", STREAM_URL, headers=headers, timeout=httpx.Timeout(timeout, read=None)
    ) as resp:
        resp.raise_for_status()
        client = sseclient.SSEClient(resp.iter_bytes())  # type: ignore[arg-type]
        for event in client.events():
            if event.event != "message" or not event.data:
                continue
            try:
                payload = json.loads(event.data)
            except json.JSONDecodeError:
                continue
            if wikis and payload.get("wiki") not in wikis:
                continue
            if namespaces is not None and int(payload.get("namespace", 0)) not in namespaces:
                continue
            rec = _parse_event(payload)
            if rec is None:
                continue
            yield rec

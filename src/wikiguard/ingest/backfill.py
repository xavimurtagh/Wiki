"""Catch-up backfill via the MediaWiki RecentChanges API.

Used when the long-running stream consumer was offline. Bounded by `rcend` so
we never blast the API. Mostly a defensive tool: in steady state the SSE
stream covers everything.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import httpx

from .. import USER_AGENT
from ..store.models import EditRecord

API_URL = "https://en.wikipedia.org/w/api.php"


def fetch_recent(
    since: datetime,
    until: datetime | None = None,
    namespace: int = 0,
    limit_per_page: int = 500,
) -> Iterator[EditRecord]:
    """Walk RecentChanges from `since` forward, yielding EditRecords.

    The MediaWiki API caps `rclimit` at 500 (5000 for bots). We page with
    `rccontinue`.
    """
    until = until or datetime.now(UTC)
    params: dict[str, str | int] = {
        "action": "query",
        "list": "recentchanges",
        "rcprop": "ids|user|userid|timestamp|title|sizes|flags|comment",
        "rctype": "edit",
        "rcnamespace": namespace,
        "rcdir": "newer",
        "rcstart": since.isoformat(),
        "rcend": until.isoformat(),
        "rclimit": limit_per_page,
        "format": "json",
        "formatversion": 2,
    }
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(timeout=30.0, headers=headers) as client:
        while True:
            resp = client.get(API_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
            for change in data.get("query", {}).get("recentchanges", []):
                rec = _to_record(change)
                if rec is not None:
                    yield rec
            cont = data.get("continue")
            if not cont:
                return
            params.update(cont)


def _to_record(change: dict) -> EditRecord | None:
    if "revid" not in change:
        return None
    user = change.get("user", "") or ""
    new_len = change.get("newlen")
    old_len = change.get("oldlen") or 0
    try:
        ts = datetime.fromisoformat(change["timestamp"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    return EditRecord(
        rev_id=change["revid"],
        parent_rev_id=change.get("old_revid"),
        wiki="enwiki",
        title=change.get("title", ""),
        page_id=change.get("pageid"),
        namespace=int(change.get("ns", 0)),
        timestamp=ts,
        editor=user,
        editor_is_anon=change.get("anon", False) is not False,
        editor_is_bot=change.get("bot", False) is not False,
        is_minor=change.get("minor", False) is not False,
        byte_delta=int((new_len or 0) - old_len),
        new_length=new_len,
        comment=change.get("comment", "") or "",
    )

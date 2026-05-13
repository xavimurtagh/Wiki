"""Editor metadata: account age, edit count.

Wikipedia exposes this via `action=query&list=users&usprop=editcount|registration`.
We cache per-editor for 12 hours: edit counts move slowly relative to the
volume of edits we process.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from .. import USER_AGENT
from ..store.db import Store

API_URL = "https://en.wikipedia.org/w/api.php"
CACHE_TTL = timedelta(hours=12)


@dataclass
class EditorProfile:
    editor: str
    is_anon: bool
    edit_count: int | None
    registration: datetime | None

    @property
    def account_age_days(self) -> int | None:
        if self.registration is None:
            return None
        return (datetime.now(UTC) - self.registration).days


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    reraise=True,
)
def _fetch_remote(editor: str) -> tuple[int | None, datetime | None]:
    params = {
        "action": "query",
        "list": "users",
        "ususers": editor,
        "usprop": "editcount|registration",
        "format": "json",
        "formatversion": 2,
    }
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(timeout=15.0, headers=headers) as client:
        resp = client.get(API_URL, params=params)
        resp.raise_for_status()
        data = resp.json()
    users = data.get("query", {}).get("users", [])
    if not users:
        return None, None
    u = users[0]
    if "missing" in u or "invalid" in u:
        return None, None
    edit_count = u.get("editcount")
    reg = u.get("registration")
    registration = None
    if reg:
        try:
            registration = datetime.fromisoformat(reg.replace("Z", "+00:00"))
        except ValueError:
            registration = None
    return edit_count, registration


def profile(store: Store, editor: str, is_anon: bool) -> EditorProfile:
    """Return a cached or freshly-fetched EditorProfile.

    Anonymous editors (IP addresses) do not have edit counts in the user table;
    we return None for the metadata and the caller treats anonymity itself as
    the signal.
    """
    if is_anon:
        return EditorProfile(editor=editor, is_anon=True, edit_count=None, registration=None)

    cutoff = datetime.now(UTC) - CACHE_TTL
    with store.cursor() as cur:
        row = cur.execute(
            "SELECT edit_count, registration, cached_at FROM editor_cache WHERE editor = ?",
            [editor],
        ).fetchone()
    if row and row[2] and row[2].replace(tzinfo=UTC) > cutoff:
        return EditorProfile(editor=editor, is_anon=False, edit_count=row[0], registration=row[1])

    edit_count, registration = _fetch_remote(editor)
    with store.cursor() as cur:
        cur.execute(
            "INSERT OR REPLACE INTO editor_cache (editor, edit_count, registration) VALUES (?,?,?)",
            [editor, edit_count, registration],
        )
    return EditorProfile(
        editor=editor, is_anon=False, edit_count=edit_count, registration=registration
    )

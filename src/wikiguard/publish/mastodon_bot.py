"""Post incidents to Mastodon.

Conservative defaults: only posts incidents whose confidence is at least 0.75,
have at least 3 edits and 2 distinct editors. Capped at 1 toot/day. Marks
incidents as `published=TRUE` to avoid double-posting.

The first 14 days of operation should run in `--dry-run` mode: the bot logs
what it WOULD post, and a human approves before flipping the switch.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime

from mastodon import Mastodon  # type: ignore[import-untyped]

from ..store.db import Store

log = logging.getLogger(__name__)

DEFAULT_MIN_CONFIDENCE = 0.75
DEFAULT_MIN_EDITS = 3
DEFAULT_MIN_DISTINCT_EDITORS = 2
DEFAULT_DAILY_CAP = 1


@dataclass
class PostingPolicy:
    min_confidence: float = DEFAULT_MIN_CONFIDENCE
    min_edits: int = DEFAULT_MIN_EDITS
    min_distinct_editors: int = DEFAULT_MIN_DISTINCT_EDITORS
    daily_cap: int = DEFAULT_DAILY_CAP


def _format_toot(inc: dict, base_url: str) -> str:
    url = f"{base_url.rstrip('/')}/incidents/{inc['id']}.html"
    cat = inc["category"].replace("_", " ")
    return (
        f"[{cat}] {inc['article']}\n\n"
        f"{inc['summary']}\n\n"
        f"Evidence: {url}\n\n"
        "(Pattern of removal observed; not an accusation of individuals.)"
    )


def candidates_to_post(
    store: Store, policy: PostingPolicy = PostingPolicy()
) -> list[dict]:
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT id, kind, article, category, confidence, edit_count,
                   distinct_editors, first_edit_at, last_edit_at, summary
            FROM incidents
            WHERE published = FALSE
              AND confidence >= ?
              AND edit_count >= ?
              AND distinct_editors >= ?
            ORDER BY confidence DESC, last_edit_at DESC
            """,
            [policy.min_confidence, policy.min_edits, policy.min_distinct_editors],
        ).fetchall()
    cols = [
        "id", "kind", "article", "category", "confidence", "edit_count",
        "distinct_editors", "first_edit_at", "last_edit_at", "summary",
    ]
    return [dict(zip(cols, r)) for r in rows]


def _posted_today(store: Store) -> int:
    today = datetime.now(UTC).date()
    with store.cursor() as cur:
        row = cur.execute(
            """
            SELECT count(*) FROM incidents
            WHERE published = TRUE
              AND created_at >= ?
            """,
            [datetime.combine(today, datetime.min.time(), tzinfo=UTC)],
        ).fetchone()
    return int(row[0]) if row else 0


def mark_published(store: Store, incident_id: str) -> None:
    with store.cursor() as cur:
        cur.execute(
            "UPDATE incidents SET published = TRUE WHERE id = ?", [incident_id]
        )


def post(
    store: Store,
    base_url: str,
    dry_run: bool = True,
    policy: PostingPolicy = PostingPolicy(),
) -> list[str]:
    """Returns list of toot bodies attempted (logged-and-skipped or posted)."""
    posted_today = _posted_today(store)
    remaining = max(0, policy.daily_cap - posted_today)
    if remaining <= 0:
        log.info("daily cap reached (%d); nothing to post", policy.daily_cap)
        return []

    cands = candidates_to_post(store, policy)[:remaining]
    posted: list[str] = []
    if not cands:
        return []

    client: Mastodon | None = None
    if not dry_run:
        access_token = os.environ.get("MASTODON_ACCESS_TOKEN")
        api_base = os.environ.get("MASTODON_API_BASE_URL")
        if not (access_token and api_base):
            log.error(
                "MASTODON_ACCESS_TOKEN / MASTODON_API_BASE_URL not set; "
                "refusing to post"
            )
            return []
        client = Mastodon(access_token=access_token, api_base_url=api_base)

    for inc in cands:
        body = _format_toot(inc, base_url)
        if dry_run or client is None:
            log.info("[dry-run] would post:\n%s", body)
        else:
            client.toot(body)
            mark_published(store, inc["id"])
        posted.append(body)
    return posted

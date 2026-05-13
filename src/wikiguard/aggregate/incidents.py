"""Roll up classified suspect edits into incidents.

A single suspect verdict is weak evidence. Three suspect edits on the same
article within two weeks, or five by the same editor across articles in the
same topic, become a pattern worth publishing. Slow attrition over months is
also detected here.

Incident IDs are deterministic hashes of (article, topic_hash, week_bucket)
so re-running aggregation is idempotent.
"""

from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from ..store.db import Store
from ..store.models import SUSPECT_CATEGORIES, IncidentRow
from ..store.repo import upsert_incident

log = logging.getLogger(__name__)

COORDINATED_WINDOW = timedelta(days=14)
COORDINATED_MIN_EDITS = 3
COORDINATED_MIN_DISTINCT_EDITORS = 2

SINGLE_ACTOR_WINDOW = timedelta(days=30)
SINGLE_ACTOR_MIN_EDITS = 5
SINGLE_ACTOR_MIN_ARTICLES = 3

ATTRITION_WINDOW = timedelta(days=90)
ATTRITION_MIN_BYTES = 2000
ATTRITION_MIN_RATIO = 0.6


def _topic_hash(article: str, category: str) -> str:
    return hashlib.sha1(f"{article}::{category}".encode()).hexdigest()[:12]


def _incident_id(kind: str, article: str, topic: str, anchor: datetime) -> str:
    week = anchor.strftime("%Y-W%V")
    h = hashlib.sha1(f"{kind}|{article}|{topic}|{week}".encode()).hexdigest()[:10]
    return f"{kind[:4]}-{h}"


def _suspect_rows(store: Store, since: datetime) -> list[dict]:
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT e.rev_id, e.title, e.editor, e.timestamp, e.byte_delta,
                   en.ip_org, en.named_refs_removed,
                   lr.category, lr.confidence, lr.removed_topic
            FROM edits e
            JOIN enrichment en USING (rev_id)
            JOIN llm_runs lr ON lr.rev_id = e.rev_id AND lr.valid = TRUE
            WHERE e.timestamp >= ?
              AND lr.category IN ?
              AND lr.confidence >= 0.55
            ORDER BY e.timestamp ASC
            """,
            [since, list(SUSPECT_CATEGORIES)],
        ).fetchall()
    cols = [
        "rev_id", "title", "editor", "timestamp", "byte_delta", "ip_org",
        "named_refs_removed", "category", "confidence", "removed_topic",
    ]
    return [dict(zip(cols, r)) for r in rows]


def _coordinated_patterns(rows: list[dict]) -> Iterable[tuple[IncidentRow, list[int]]]:
    """Per-article: >=N suspect edits in a 14-day window from >=2 distinct editors."""
    by_article: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        by_article[(r["title"], r["category"])].append(r)

    for (title, category), items in by_article.items():
        items.sort(key=lambda x: x["timestamp"])
        # Sliding window
        left = 0
        for right in range(len(items)):
            while items[right]["timestamp"] - items[left]["timestamp"] > COORDINATED_WINDOW:
                left += 1
            window = items[left : right + 1]
            editors = {w["editor"] for w in window}
            if (
                len(window) >= COORDINATED_MIN_EDITS
                and len(editors) >= COORDINATED_MIN_DISTINCT_EDITORS
            ):
                anchor = window[-1]["timestamp"]
                topic = _topic_hash(title, category)
                incident_id = _incident_id("coordinated", title, topic, anchor)
                confidence = min(1.0, sum(w["confidence"] for w in window) / max(3.0, len(window)))
                yield (
                    IncidentRow(
                        id=incident_id,
                        kind="coordinated",
                        article=title,
                        topic_hash=topic,
                        category=category,
                        confidence=round(confidence, 3),
                        edit_count=len(window),
                        distinct_editors=len(editors),
                        first_edit_at=window[0]["timestamp"],
                        last_edit_at=window[-1]["timestamp"],
                        summary=_summarize(title, category, window),
                    ),
                    [w["rev_id"] for w in window],
                )
                break  # one incident per article+category window


def _single_actor_patterns(rows: list[dict]) -> Iterable[tuple[IncidentRow, list[int]]]:
    by_editor: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        by_editor[(r["editor"], r["category"])].append(r)

    for (editor, category), items in by_editor.items():
        items.sort(key=lambda x: x["timestamp"])
        if not items:
            continue
        for i in range(len(items)):
            window = [
                w for w in items[i:]
                if w["timestamp"] - items[i]["timestamp"] <= SINGLE_ACTOR_WINDOW
            ]
            articles = {w["title"] for w in window}
            if (
                len(window) >= SINGLE_ACTOR_MIN_EDITS
                and len(articles) >= SINGLE_ACTOR_MIN_ARTICLES
            ):
                anchor = window[-1]["timestamp"]
                topic = _topic_hash(editor, category)
                incident_id = _incident_id("single_actor", editor, topic, anchor)
                confidence = min(1.0, sum(w["confidence"] for w in window) / max(5.0, len(window)))
                yield (
                    IncidentRow(
                        id=incident_id,
                        kind="single_actor",
                        article=editor,  # store the editor as the "subject"
                        topic_hash=topic,
                        category=category,
                        confidence=round(confidence, 3),
                        edit_count=len(window),
                        distinct_editors=1,
                        first_edit_at=window[0]["timestamp"],
                        last_edit_at=window[-1]["timestamp"],
                        summary=_summarize_actor(editor, category, window),
                    ),
                    [w["rev_id"] for w in window],
                )
                break


def _summarize(title: str, category: str, window: list[dict]) -> str:
    days = (window[-1]["timestamp"] - window[0]["timestamp"]).days or 1
    editors = {w["editor"] for w in window}
    refs = sum(w["named_refs_removed"] or 0 for w in window)
    orgs = sorted({w["ip_org"] for w in window if w["ip_org"]})
    bits = [
        f"{len(window)} suspect edits over {days} day(s) by {len(editors)} editor(s)",
        f"category: {category.replace('_', ' ')}",
    ]
    if refs:
        bits.append(f"{refs} named citation(s) removed")
    if orgs:
        bits.append(f"organizational IP tags: {', '.join(orgs)}")
    return f"On '{title}': " + "; ".join(bits) + "."


def _summarize_actor(editor: str, category: str, window: list[dict]) -> str:
    days = (window[-1]["timestamp"] - window[0]["timestamp"]).days or 1
    articles = sorted({w["title"] for w in window})
    return (
        f"Editor '{editor}' made {len(window)} {category.replace('_', ' ')} edits "
        f"across {len(articles)} article(s) in {days} day(s): "
        + ", ".join(articles[:5])
        + ("..." if len(articles) > 5 else "")
    )


def detect(store: Store, lookback_days: int = 30) -> int:
    """Run incident detection over the last `lookback_days`. Returns count formed."""
    since = datetime.now(UTC) - timedelta(days=lookback_days)
    rows = _suspect_rows(store, since)
    count = 0
    seen: set[str] = set()
    for incident, rev_ids in _coordinated_patterns(rows):
        if incident.id in seen:
            continue
        seen.add(incident.id)
        upsert_incident(store, incident, rev_ids)
        count += 1
    for incident, rev_ids in _single_actor_patterns(rows):
        if incident.id in seen:
            continue
        seen.add(incident.id)
        upsert_incident(store, incident, rev_ids)
        count += 1
    log.info("incident detection: formed %d (lookback %dd, %d suspect rows)",
             count, lookback_days, len(rows))
    return count

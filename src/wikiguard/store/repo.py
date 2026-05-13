"""Read/write helpers on top of `Store`. Kept separate so `db.py` only owns
schema and connection lifecycle."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from .db import Store
from .models import EditRecord, EnrichmentRecord, IncidentRow


def upsert_edit(store: Store, edit: EditRecord) -> None:
    with store.cursor() as cur:
        cur.execute(
            """
            INSERT OR REPLACE INTO edits (
                rev_id, parent_rev_id, wiki, title, page_id, namespace,
                timestamp, editor, editor_is_anon, editor_is_bot, is_minor,
                byte_delta, new_length, comment
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                edit.rev_id, edit.parent_rev_id, edit.wiki, edit.title,
                edit.page_id, edit.namespace, edit.timestamp, edit.editor,
                edit.editor_is_anon, edit.editor_is_bot, edit.is_minor,
                edit.byte_delta, edit.new_length, edit.comment,
            ],
        )


def upsert_enrichment(store: Store, enr: EnrichmentRecord) -> None:
    with store.cursor() as cur:
        cur.execute(
            """
            INSERT OR REPLACE INTO enrichment (
                rev_id, ref_count_before, ref_count_after, named_refs_removed,
                removed_text, added_text, diff_hash,
                liftwing_damaging, liftwing_goodfaith, liftwing_revertrisk,
                ip_org, ip_org_confidence,
                editor_edit_count, editor_account_age_days,
                reverts_rev_id, reverted_by_rev_id
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                enr.rev_id, enr.ref_count_before, enr.ref_count_after,
                enr.named_refs_removed, enr.removed_text, enr.added_text,
                enr.diff_hash, enr.liftwing_damaging, enr.liftwing_goodfaith,
                enr.liftwing_revertrisk, enr.ip_org, enr.ip_org_confidence,
                enr.editor_edit_count, enr.editor_account_age_days,
                enr.reverts_rev_id, enr.reverted_by_rev_id,
            ],
        )


def record_llm_run(
    store: Store,
    rev_id: int,
    prompt_version: str,
    model: str,
    prompt_hash: str,
    raw_output: str,
    category: str | None,
    confidence: float | None,
    removed_topic: str | None,
    legitimate_explanation: str | None,
    evidence_spans: str | None,
    valid: bool,
) -> None:
    with store.cursor() as cur:
        cur.execute(
            """
            INSERT INTO llm_runs (
                id, rev_id, prompt_version, model, prompt_hash, raw_output,
                category, confidence, removed_topic, legitimate_explanation,
                evidence_spans, valid
            ) VALUES (nextval('llm_runs_seq'),?,?,?,?,?,?,?,?,?,?,?)
            """,
            [
                rev_id, prompt_version, model, prompt_hash, raw_output,
                category, confidence, removed_topic, legitimate_explanation,
                evidence_spans, valid,
            ],
        )


def upsert_incident(
    store: Store,
    incident: IncidentRow,
    rev_ids: Iterable[int],
) -> None:
    with store.cursor() as cur:
        cur.execute(
            """
            INSERT OR REPLACE INTO incidents (
                id, kind, article, topic_hash, category, confidence,
                edit_count, distinct_editors, first_edit_at, last_edit_at,
                summary, published
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?, COALESCE(
                (SELECT published FROM incidents WHERE id = ?), FALSE
            ))
            """,
            [
                incident.id, incident.kind, incident.article, incident.topic_hash,
                incident.category, incident.confidence, incident.edit_count,
                incident.distinct_editors, incident.first_edit_at,
                incident.last_edit_at, incident.summary, incident.id,
            ],
        )
        cur.execute("DELETE FROM incident_edits WHERE incident_id = ?", [incident.id])
        for rid in rev_ids:
            cur.execute(
                "INSERT INTO incident_edits (incident_id, rev_id) VALUES (?, ?)",
                [incident.id, rid],
            )


def recent_candidates(
    store: Store,
    since: datetime,
    min_confidence: float = 0.5,
) -> list[dict]:
    """Pull recently classified suspect edits joined with their enrichment."""
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT e.rev_id, e.title, e.editor, e.editor_is_anon,
                   e.timestamp, e.byte_delta, e.comment,
                   en.ip_org, en.liftwing_damaging, en.liftwing_revertrisk,
                   en.named_refs_removed, en.removed_text,
                   lr.category, lr.confidence, lr.removed_topic,
                   lr.legitimate_explanation
            FROM edits e
            LEFT JOIN enrichment en USING (rev_id)
            LEFT JOIN llm_runs lr ON lr.rev_id = e.rev_id AND lr.valid = TRUE
            WHERE e.timestamp >= ?
              AND lr.confidence IS NOT NULL
              AND lr.confidence >= ?
            ORDER BY e.timestamp DESC
            """,
            [since, min_confidence],
        ).fetchall()
    cols = [
        "rev_id", "title", "editor", "editor_is_anon", "timestamp", "byte_delta",
        "comment", "ip_org", "liftwing_damaging", "liftwing_revertrisk",
        "named_refs_removed", "removed_text", "category", "confidence",
        "removed_topic", "legitimate_explanation",
    ]
    return [dict(zip(cols, r)) for r in rows]


def incidents_for_publishing(store: Store, limit: int = 200) -> list[dict]:
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT id, kind, article, category, confidence, edit_count,
                   distinct_editors, first_edit_at, last_edit_at, summary,
                   published
            FROM incidents
            ORDER BY last_edit_at DESC
            LIMIT ?
            """,
            [limit],
        ).fetchall()
    cols = [
        "id", "kind", "article", "category", "confidence", "edit_count",
        "distinct_editors", "first_edit_at", "last_edit_at", "summary",
        "published",
    ]
    return [dict(zip(cols, r)) for r in rows]


def incident_evidence(store: Store, incident_id: str) -> list[dict]:
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT e.rev_id, e.parent_rev_id, e.title, e.editor, e.editor_is_anon,
                   e.timestamp, e.byte_delta, e.comment,
                   en.ip_org, en.named_refs_removed, en.removed_text,
                   en.liftwing_damaging, en.liftwing_revertrisk,
                   lr.category, lr.confidence, lr.removed_topic,
                   lr.legitimate_explanation
            FROM incident_edits ie
            JOIN edits e ON e.rev_id = ie.rev_id
            LEFT JOIN enrichment en ON en.rev_id = e.rev_id
            LEFT JOIN llm_runs lr ON lr.rev_id = e.rev_id AND lr.valid = TRUE
            WHERE ie.incident_id = ?
            ORDER BY e.timestamp ASC
            """,
            [incident_id],
        ).fetchall()
    cols = [
        "rev_id", "parent_rev_id", "title", "editor", "editor_is_anon",
        "timestamp", "byte_delta", "comment", "ip_org", "named_refs_removed",
        "removed_text", "liftwing_damaging", "liftwing_revertrisk", "category",
        "confidence", "removed_topic", "legitimate_explanation",
    ]
    return [dict(zip(cols, r)) for r in rows]


def revert_chain_around(
    store: Store, title: str, around: datetime, window: timedelta = timedelta(hours=24)
) -> list[dict]:
    """Used by the revert-chain heuristic. Cheap because of the title index."""
    lo = around - window
    hi = around + window
    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT rev_id, parent_rev_id, timestamp, byte_delta, editor, comment
            FROM edits
            WHERE title = ? AND timestamp BETWEEN ? AND ?
            ORDER BY timestamp ASC
            """,
            [title, lo, hi],
        ).fetchall()
    cols = ["rev_id", "parent_rev_id", "timestamp", "byte_delta", "editor", "comment"]
    return [dict(zip(cols, r)) for r in rows]

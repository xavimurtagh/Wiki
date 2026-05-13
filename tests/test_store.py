from datetime import UTC, datetime
from pathlib import Path

from wikiguard.store.db import Store
from wikiguard.store.models import EditRecord, EnrichmentRecord, IncidentRow
from wikiguard.store.repo import (
    incidents_for_publishing,
    record_llm_run,
    upsert_edit,
    upsert_enrichment,
    upsert_incident,
)


def _edit(rev_id: int, **k) -> EditRecord:
    base = dict(
        rev_id=rev_id, parent_rev_id=rev_id - 1, wiki="enwiki", title="Theranos",
        page_id=42, namespace=0, timestamp=datetime(2024, 1, 1, 12, tzinfo=UTC),
        editor="bob", editor_is_anon=False, editor_is_bot=False, is_minor=False,
        byte_delta=-500, new_length=10_000, comment="trimming",
    )
    base.update(k)
    return EditRecord(**base)


def test_round_trip_edits_and_enrichment(tmp_path: Path):
    store = Store(tmp_path / "test.duckdb")
    e = _edit(100)
    upsert_edit(store, e)
    upsert_enrichment(store, EnrichmentRecord(rev_id=100, removed_text="x", added_text=""))

    with store.cursor() as cur:
        row = cur.execute("SELECT title FROM edits WHERE rev_id = 100").fetchone()
    assert row[0] == "Theranos"


def test_llm_run_recorded(tmp_path: Path):
    store = Store(tmp_path / "test.duckdb")
    upsert_edit(store, _edit(101))
    upsert_enrichment(store, EnrichmentRecord(rev_id=101))
    record_llm_run(
        store, rev_id=101, prompt_version="v1", model="qwen2.5:7b",
        prompt_hash="abc123", raw_output='{"...": "..."}',
        category="sourced_criticism_removal", confidence=0.8,
        removed_topic="criminal charge", legitimate_explanation="BLP",
        evidence_spans='["span"]', valid=True,
    )
    with store.cursor() as cur:
        row = cur.execute(
            "SELECT category, confidence FROM llm_runs WHERE rev_id = 101"
        ).fetchone()
    assert row[0] == "sourced_criticism_removal"
    assert row[1] == 0.8


def test_incident_round_trip(tmp_path: Path):
    store = Store(tmp_path / "test.duckdb")
    upsert_edit(store, _edit(200))
    upsert_edit(store, _edit(201))
    inc = IncidentRow(
        id="test-1", kind="coordinated", article="Theranos",
        topic_hash="abc", category="sourced_criticism_removal", confidence=0.82,
        edit_count=2, distinct_editors=2,
        first_edit_at=datetime(2024, 1, 1, tzinfo=UTC),
        last_edit_at=datetime(2024, 1, 10, tzinfo=UTC),
        summary="test",
    )
    upsert_incident(store, inc, [200, 201])
    rows = incidents_for_publishing(store)
    assert any(r["id"] == "test-1" for r in rows)

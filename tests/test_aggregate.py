from datetime import UTC, datetime, timedelta
from pathlib import Path

from wikiguard.aggregate.incidents import detect
from wikiguard.store.db import Store
from wikiguard.store.models import EditRecord, EnrichmentRecord
from wikiguard.store.repo import record_llm_run, upsert_edit, upsert_enrichment


def _populate_suspect_edits(
    store: Store,
    *,
    title: str,
    n: int,
    distinct_editors: int,
    base_time: datetime,
    category: str = "sourced_criticism_removal",
) -> None:
    for i in range(n):
        editor = f"editor_{i % distinct_editors}"
        rev_id = 1000 + i
        edit = EditRecord(
            rev_id=rev_id, parent_rev_id=rev_id - 1, wiki="enwiki", title=title,
            page_id=1, namespace=0, timestamp=base_time + timedelta(days=i),
            editor=editor, editor_is_anon=False, editor_is_bot=False,
            is_minor=False, byte_delta=-500, new_length=10_000, comment="",
        )
        upsert_edit(store, edit)
        upsert_enrichment(store, EnrichmentRecord(rev_id=rev_id))
        record_llm_run(
            store, rev_id=rev_id, prompt_version="v1", model="test",
            prompt_hash="h", raw_output="{}", category=category, confidence=0.8,
            removed_topic="t", legitimate_explanation="ok",
            evidence_spans="[]", valid=True,
        )


def test_coordinated_incident_forms(tmp_path: Path):
    store = Store(tmp_path / "a.duckdb")
    base = datetime.now(UTC) - timedelta(days=5)
    _populate_suspect_edits(store, title="Theranos", n=3, distinct_editors=2, base_time=base)
    count = detect(store, lookback_days=30)
    assert count >= 1


def test_lone_editor_does_not_trigger_coordinated(tmp_path: Path):
    store = Store(tmp_path / "b.duckdb")
    base = datetime.now(UTC) - timedelta(days=5)
    _populate_suspect_edits(store, title="Theranos", n=3, distinct_editors=1, base_time=base)
    # 3 edits but only 1 editor -> no coordinated incident,
    # and only 1 article -> no single-actor incident either.
    count = detect(store, lookback_days=30)
    assert count == 0

from datetime import UTC, datetime
from pathlib import Path

from wikiguard.publish.feed import write_json_feed, write_rss
from wikiguard.publish.site_build import build
from wikiguard.store.db import Store
from wikiguard.store.models import EditRecord, EnrichmentRecord, IncidentRow
from wikiguard.store.repo import (
    record_llm_run,
    upsert_edit,
    upsert_enrichment,
    upsert_incident,
)


def _seed(store: Store) -> None:
    edit = EditRecord(
        rev_id=999, parent_rev_id=998, wiki="enwiki", title="Theranos",
        page_id=1, namespace=0, timestamp=datetime(2024, 6, 1, tzinfo=UTC),
        editor="alice", editor_is_anon=False, editor_is_bot=False, is_minor=False,
        byte_delta=-500, new_length=10_000, comment="trimming undue weight",
    )
    upsert_edit(store, edit)
    upsert_enrichment(
        store,
        EnrichmentRecord(
            rev_id=999, removed_text="indicted on fraud charges",
            added_text="", named_refs_removed=1, liftwing_revertrisk=0.7,
        ),
    )
    record_llm_run(
        store, rev_id=999, prompt_version="v1", model="test",
        prompt_hash="h", raw_output="{}",
        category="sourced_criticism_removal", confidence=0.85,
        removed_topic="criminal charge", legitimate_explanation="BLP concern",
        evidence_spans="[]", valid=True,
    )
    inc = IncidentRow(
        id="coor-abc123", kind="coordinated", article="Theranos",
        topic_hash="t1", category="sourced_criticism_removal", confidence=0.82,
        edit_count=3, distinct_editors=2,
        first_edit_at=datetime(2024, 5, 25, tzinfo=UTC),
        last_edit_at=datetime(2024, 6, 1, tzinfo=UTC),
        summary="three suspect edits over a week",
    )
    upsert_incident(store, inc, [999])


def test_site_build_produces_index_and_pages(tmp_path: Path):
    store = Store(tmp_path / "site.duckdb")
    _seed(store)
    out = tmp_path / "public"
    build(store, output_dir=out)
    assert (out / "index.html").exists()
    assert (out / "about.html").exists()
    assert (out / "incidents" / "coor-abc123.html").exists()
    body = (out / "incidents" / "coor-abc123.html").read_text()
    assert "Theranos" in body
    assert "https://en.wikipedia.org/w/index.php?diff=999" in body


def test_feeds_validate(tmp_path: Path):
    store = Store(tmp_path / "site.duckdb")
    _seed(store)
    out = tmp_path / "public"
    write_json_feed(store, output_dir=out, base_url="https://example.org")
    write_rss(store, output_dir=out, base_url="https://example.org")
    import json
    feed = json.loads((out / "feed.json").read_text())
    assert feed["version"].startswith("https://jsonfeed.org")
    assert len(feed["items"]) >= 1
    rss = (out / "feed.xml").read_text()
    assert "<rss" in rss and "Theranos" in rss

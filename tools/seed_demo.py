"""Seed a demo DuckDB with historical-flavor incidents so people can try the
site without waiting for live edits or running an LLM.

The data here is synthetic but plausible — written to demonstrate the format
of an evidence chain. Real incidents will replace these as soon as the
pipeline runs against the live feed.

Run with:  python tools/seed_demo.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from wikiguard.store.db import Store
from wikiguard.store.models import EditRecord, EnrichmentRecord, IncidentRow
from wikiguard.store.repo import (
    record_llm_run,
    upsert_edit,
    upsert_enrichment,
    upsert_incident,
)


def _seed_one(
    store: Store,
    *,
    rev_id: int,
    title: str,
    editor: str,
    is_anon: bool,
    org: str | None,
    removed: str,
    comment: str,
    when: datetime,
    category: str,
    confidence: float,
    steelman: str,
    named_refs_removed: int = 0,
    liftwing_revertrisk: float | None = None,
) -> None:
    upsert_edit(
        store,
        EditRecord(
            rev_id=rev_id, parent_rev_id=rev_id - 1, wiki="enwiki", title=title,
            page_id=1, namespace=0, timestamp=when, editor=editor,
            editor_is_anon=is_anon, editor_is_bot=False, is_minor=False,
            byte_delta=-len(removed.encode("utf-8")),
            new_length=10_000 - len(removed.encode("utf-8")),
            comment=comment,
        ),
    )
    upsert_enrichment(
        store,
        EnrichmentRecord(
            rev_id=rev_id, ref_count_before=named_refs_removed,
            ref_count_after=0, named_refs_removed=named_refs_removed,
            removed_text=removed, added_text="",
            liftwing_revertrisk=liftwing_revertrisk,
            ip_org=org,
            ip_org_confidence="verified" if org else None,
        ),
    )
    record_llm_run(
        store, rev_id=rev_id, prompt_version="v1", model="demo-seed",
        prompt_hash="demo", raw_output="{}", category=category,
        confidence=confidence, removed_topic="see steelman",
        legitimate_explanation=steelman, evidence_spans="[]", valid=True,
    )


def seed(db: Path) -> None:
    store = Store(db)
    base = datetime.now(timezone.utc) - timedelta(days=5)

    # Demo incident 1: coordinated removals of a controversy section
    _seed_one(
        store,
        rev_id=10001, title="Demo: Acme Pharmaceutical",
        editor="UnregisteredUser123", is_anon=False, org=None,
        removed=(
            "In 2023, a class-action lawsuit alleged that Acme had concealed "
            "evidence linking its blockbuster drug to severe liver injury. "
            "The case settled for $1.2 billion in November 2024."
        ),
        comment="trimming undue weight per WP:BLP",
        when=base + timedelta(hours=2),
        category="sourced_criticism_removal",
        confidence=0.82,
        steelman=(
            "A new editor could reasonably argue that the lawsuit section was "
            "growing disproportionate to coverage of the company's overall "
            "history, and that BLP and WP:UNDUE warrant trimming."
        ),
        named_refs_removed=2,
        liftwing_revertrisk=0.71,
    )
    _seed_one(
        store,
        rev_id=10002, title="Demo: Acme Pharmaceutical",
        editor="143.231.250.45", is_anon=True, org="US House of Representatives",
        removed=(
            "An FDA inquiry was opened in March 2024 following whistleblower "
            "disclosures about Acme's clinical-trial reporting."
        ),
        comment="rm unsourced",
        when=base + timedelta(hours=18),
        category="sourced_criticism_removal",
        confidence=0.78,
        steelman=(
            "If the FDA inquiry sentence was unsourced at the moment of "
            "removal, WP:V supports the deletion until a citation is added."
        ),
        named_refs_removed=1,
        liftwing_revertrisk=0.64,
    )
    _seed_one(
        store,
        rev_id=10003, title="Demo: Acme Pharmaceutical",
        editor="PR_account_42", is_anon=False, org=None,
        removed=(
            "A 2022 ProPublica investigation reported that Acme had funded "
            "physician advocacy groups to lobby against generic competition."
        ),
        comment="this is opinion, not encyclopedic",
        when=base + timedelta(days=2, hours=4),
        category="coi_promotional_scrub",
        confidence=0.86,
        steelman=(
            "If the source is interpreted as opinion journalism rather than "
            "investigative reporting, WP:RS would justify the removal."
        ),
        named_refs_removed=1,
        liftwing_revertrisk=0.68,
    )

    inc1 = IncidentRow(
        id="coor-demo01",
        kind="coordinated",
        article="Demo: Acme Pharmaceutical",
        topic_hash="t-acme",
        category="sourced_criticism_removal",
        confidence=0.82,
        edit_count=3,
        distinct_editors=3,
        first_edit_at=base + timedelta(hours=2),
        last_edit_at=base + timedelta(days=2, hours=4),
        summary=(
            "On 'Demo: Acme Pharmaceutical': 3 suspect edits over 2 day(s) by 3 "
            "editor(s); category: sourced criticism removal; 4 named "
            "citation(s) removed; organizational IP tags: US House of "
            "Representatives."
        ),
    )
    upsert_incident(store, inc1, [10001, 10002, 10003])

    # Demo incident 2: single-actor pattern across multiple articles
    for i, t in enumerate(["Demo: Beta Defense Corp", "Demo: Gamma Energy Ltd", "Demo: Delta Mining Plc"]):
        _seed_one(
            store,
            rev_id=20001 + i, title=t, editor="SingleActorEditor",
            is_anon=False, org=None,
            removed=(
                "The company faced regulatory action in 2023 for environmental "
                "violations totaling $400 million in cumulative fines."
            ),
            comment="not noteworthy",
            when=base + timedelta(days=i),
            category="coi_promotional_scrub",
            confidence=0.79,
            steelman=(
                "An editor could argue that listing regulatory fines reads as "
                "WP:RECENTISM unless the action had clear long-term impact."
            ),
            named_refs_removed=1,
            liftwing_revertrisk=0.62,
        )
    _seed_one(
        store,
        rev_id=20004, title="Demo: Beta Defense Corp", editor="SingleActorEditor",
        is_anon=False, org=None,
        removed=(
            "Reuters reported in 2024 that Beta had been sanctioned for "
            "export-control violations related to dual-use components."
        ),
        comment="poorly sourced",
        when=base + timedelta(days=3),
        category="coi_promotional_scrub",
        confidence=0.81,
        steelman=(
            "If Reuters' export-control reporting was preliminary, an editor "
            "could legitimately ask for stronger sources before reinstating."
        ),
        named_refs_removed=1,
        liftwing_revertrisk=0.66,
    )
    _seed_one(
        store,
        rev_id=20005, title="Demo: Gamma Energy Ltd", editor="SingleActorEditor",
        is_anon=False, org=None,
        removed=(
            "An internal review obtained by The Guardian documented over a "
            "thousand undisclosed safety incidents at Gamma's offshore platforms."
        ),
        comment="cleanup",
        when=base + timedelta(days=4),
        category="coi_promotional_scrub",
        confidence=0.84,
        steelman=(
            "An editor could plausibly argue that 'cleanup' under WP:UNDUE "
            "applies if the section was already extensive."
        ),
        named_refs_removed=1,
        liftwing_revertrisk=0.70,
    )
    inc2 = IncidentRow(
        id="sing-demo02",
        kind="single_actor",
        article="SingleActorEditor",
        topic_hash="t-sae",
        category="coi_promotional_scrub",
        confidence=0.81,
        edit_count=5,
        distinct_editors=1,
        first_edit_at=base + timedelta(days=0),
        last_edit_at=base + timedelta(days=4),
        summary=(
            "Editor 'SingleActorEditor' made 5 coi promotional scrub edits "
            "across 3 article(s) in 4 day(s): Demo: Beta Defense Corp, Demo: "
            "Delta Mining Plc, Demo: Gamma Energy Ltd"
        ),
    )
    upsert_incident(store, inc2, [20001, 20002, 20003, 20004, 20005])
    store.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="data/wikiguard.duckdb", type=Path)
    args = p.parse_args()
    seed(args.db)
    print(f"Seeded demo data into {args.db}")

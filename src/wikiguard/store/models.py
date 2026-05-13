"""Typed record shapes for the data we store.

Pydantic for ingest/enrichment payloads, plain dataclasses for read-side
projections (incident summaries, feed rows). Pydantic gives us validation and
JSON serialization on the boundary; dataclasses are lighter on the hot path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field


class EditRecord(BaseModel):
    """One row from the EventStreams `recentchange` feed, normalized."""

    rev_id: int
    parent_rev_id: int | None
    wiki: str
    title: str
    page_id: int | None
    namespace: int
    timestamp: datetime
    editor: str
    editor_is_anon: bool
    editor_is_bot: bool
    is_minor: bool
    byte_delta: int
    new_length: int | None = None
    comment: str = ""


class EnrichmentRecord(BaseModel):
    rev_id: int
    ref_count_before: int | None = None
    ref_count_after: int | None = None
    named_refs_removed: int = 0
    removed_text: str = ""
    added_text: str = ""
    diff_hash: str = ""
    liftwing_damaging: float | None = None
    liftwing_goodfaith: float | None = None
    liftwing_revertrisk: float | None = None
    ip_org: str | None = None
    ip_org_confidence: str | None = None
    editor_edit_count: int | None = None
    editor_account_age_days: int | None = None
    reverts_rev_id: int | None = None
    reverted_by_rev_id: int | None = None


@dataclass
class IncidentRow:
    id: str
    kind: str
    article: str
    topic_hash: str
    category: str
    confidence: float
    edit_count: int
    distinct_editors: int
    first_edit_at: datetime
    last_edit_at: datetime
    summary: str


class Verdict(BaseModel):
    """The LLM's structured judgment on a single edit.

    `legitimate_explanation` is required *before* `category`: the prompt forces
    the model to steelman the edit before classifying. This drops false-positive
    accusations significantly in dev testing.
    """

    legitimate_explanation: str = Field(
        ..., description="Best-faith reading of why this edit could be legitimate."
    )
    category: str
    removed_topic: str
    evidence_spans: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


VERDICT_CATEGORIES = {
    "scandal_or_controversy_removal",
    "sourced_criticism_removal",
    "coi_promotional_scrub",
    "pov_softening",
    "undue_weight_correction",
    "routine_cleanup",
    "vandalism_obvious",
    "uncertain",
}

# Categories considered worth surfacing as potential censorship.
SUSPECT_CATEGORIES = {
    "scandal_or_controversy_removal",
    "sourced_criticism_removal",
    "coi_promotional_scrub",
    "pov_softening",
}

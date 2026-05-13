"""Stage-by-stage filtering from the raw stream to LLM candidates.

The cascade is *ordered cheapest first*. Earlier stages drop ~99% of events
using nothing but the EventStreams payload; only the survivors pay the cost of
network calls (diff fetch, Lift Wing, IP intel).

Each stage logs a counter so we can later track funnel ratios and tune
thresholds against ground truth.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..enrich import diff as diff_mod
from ..enrich import liftwing, refs
from ..enrich.ip_intel import IpRangeIndex
from ..enrich.revisions import profile as editor_profile
from ..ingest.watchlist import Watchlist
from ..store.db import Store
from ..store.models import EditRecord, EnrichmentRecord
from ..store.repo import upsert_enrichment
from . import rules

log = logging.getLogger(__name__)


@dataclass
class Thresholds:
    min_bytes_removed: int = 200
    min_ratio_removed: float = 0.15
    new_account_age_days: int = 30
    new_account_edit_count: int = 100
    damaging_threshold: float = 0.5
    goodfaith_threshold: float = 0.4
    revertrisk_threshold: float = 0.6
    enable_liftwing: bool = True

    @classmethod
    def load(cls, path: Path | str = Path("config/thresholds.yaml")) -> Thresholds:
        p = Path(path)
        if not p.exists():
            return cls()
        data = yaml.safe_load(p.read_text()) or {}
        return cls(**{k: v for k, v in data.items() if hasattr(cls, k)})


@dataclass
class CascadeResult:
    edit: EditRecord
    enrichment: EnrichmentRecord
    score: float
    reasons: list[str] = field(default_factory=list)

    @property
    def passes(self) -> bool:
        return self.score > 0


def _heuristic_score(
    edit: EditRecord,
    enr: EnrichmentRecord,
    ref_delta: refs.RefDelta,
    org_hit_confidence: str | None,
) -> tuple[float, list[str]]:
    """Hand-calibrated weighted sum.

    The weights here are chosen to make a single strong signal (a sourced
    removal from a known-org IP) clear the LLM threshold, while requiring at
    least two weaker signals together for routine anonymous edits to pass.

    Weights are versioned alongside the prompt — change them only with a
    git commit so adversarial-gaming attempts are traceable.
    """
    score = 0.0
    reasons: list[str] = []

    removed_bytes = max(0, -edit.byte_delta)
    if removed_bytes >= 1000:
        score += 1.0
        reasons.append(f"large_removal:{removed_bytes}B")
    elif removed_bytes >= 200:
        score += 0.4
        reasons.append(f"removal:{removed_bytes}B")

    if ref_delta.net_refs_removed >= 1:
        score += 1.5
        reasons.append(f"refs_removed:{ref_delta.net_refs_removed}")
    if ref_delta.named_removed:
        score += 0.5
        reasons.append(f"named_refs:{len(ref_delta.named_removed)}")

    if edit.editor_is_anon:
        score += 0.3
        reasons.append("anon_editor")

    if enr.editor_account_age_days is not None and enr.editor_edit_count is not None:
        if rules.is_suspicious_editor_profile(
            False, enr.editor_edit_count, enr.editor_account_age_days
        ):
            score += 0.7
            reasons.append("new_account")

    if enr.liftwing_revertrisk is not None and enr.liftwing_revertrisk > 0.6:
        score += 0.6
        reasons.append(f"revertrisk:{enr.liftwing_revertrisk:.2f}")
    if enr.liftwing_damaging is not None and enr.liftwing_damaging > 0.5:
        score += 0.4
        reasons.append(f"damaging:{enr.liftwing_damaging:.2f}")
    if enr.liftwing_goodfaith is not None and enr.liftwing_goodfaith < 0.4:
        score += 0.4
        reasons.append(f"low_goodfaith:{enr.liftwing_goodfaith:.2f}")

    if org_hit_confidence == "verified":
        score += 2.0
        reasons.append(f"org_ip:{enr.ip_org}")
    elif org_hit_confidence == "stale":
        score += 0.5
        reasons.append(f"org_ip_stale:{enr.ip_org}")

    return score, reasons


class Cascade:
    def __init__(
        self,
        store: Store,
        watchlist: Watchlist,
        ip_index: IpRangeIndex,
        thresholds: Thresholds | None = None,
    ) -> None:
        self.store = store
        self.watchlist = watchlist
        self.ip_index = ip_index
        self.thresholds = thresholds or Thresholds()

    def evaluate(self, edit: EditRecord) -> CascadeResult | None:
        """Run cheap filters first, then enrichment, then heuristic scoring.

        Returns None if any cheap stage rejects the edit. Returns a
        CascadeResult with `passes=False` if all stages run but the final
        score is too low to send to the LLM.
        """
        t = self.thresholds
        if not rules.is_in_namespace(edit, 0):
            return None
        if not rules.is_non_bot_non_minor(edit):
            return None
        if edit.title not in self.watchlist:
            return None
        if not rules.has_meaningful_removal(
            edit, t.min_bytes_removed, t.min_ratio_removed
        ):
            return None

        # Enrichment: diff first (we need ref counts).
        try:
            diff = diff_mod.fetch_diff(edit.rev_id, edit.parent_rev_id)
        except Exception as e:  # network errors, malformed diffs
            log.warning("diff fetch failed rev_id=%s: %s", edit.rev_id, e)
            return None

        ref_delta = refs.analyze(diff.removed_text, diff.added_text)

        enr = EnrichmentRecord(
            rev_id=edit.rev_id,
            ref_count_before=ref_delta.refs_before,
            ref_count_after=ref_delta.refs_after,
            named_refs_removed=len(ref_delta.named_removed),
            removed_text=diff.removed_text[:8000],
            added_text=diff.added_text[:8000],
            diff_hash=diff.diff_hash,
        )

        # Editor profile (cached).
        try:
            prof = editor_profile(self.store, edit.editor, edit.editor_is_anon)
            enr.editor_edit_count = prof.edit_count
            enr.editor_account_age_days = prof.account_age_days
        except Exception as e:
            log.debug("editor profile failed editor=%s: %s", edit.editor, e)

        # IP org lookup for anons.
        org_confidence: str | None = None
        if edit.editor_is_anon:
            hit = self.ip_index.lookup(edit.editor)
            if hit:
                enr.ip_org = hit.org
                enr.ip_org_confidence = hit.confidence
                org_confidence = hit.confidence

        # Lift Wing (slowest; only if not yet clearly suspicious).
        if t.enable_liftwing:
            try:
                scores = liftwing.fetch(edit.rev_id)
                enr.liftwing_damaging = scores.damaging
                enr.liftwing_goodfaith = scores.goodfaith
                enr.liftwing_revertrisk = scores.revertrisk
            except Exception as e:
                log.debug("liftwing failed rev_id=%s: %s", edit.rev_id, e)

        upsert_enrichment(self.store, enr)
        score, reasons = _heuristic_score(edit, enr, ref_delta, org_confidence)
        return CascadeResult(edit=edit, enrichment=enr, score=score, reasons=reasons)

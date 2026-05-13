"""Glue: render prompt -> LLM -> validate -> persist.

This is the choke point of the system. Every candidate edit that survives the
filter cascade arrives here and gets a structured verdict. We persist every
attempt — both valid and invalid — to llm_runs so we can re-grade later when
the prompt or model changes without losing the audit trail.
"""

from __future__ import annotations

import json
import logging

from ..filter.cascade import CascadeResult
from ..store.db import Store
from ..store.repo import record_llm_run
from .llm_client import LlmConfig, OllamaClient
from .prompts import render
from .schema import parse_verdict

log = logging.getLogger(__name__)


def _editor_history(enr_edit_count: int | None, age_days: int | None, is_anon: bool) -> str:
    if is_anon:
        return "anonymous (IP-only edit)"
    parts = []
    if enr_edit_count is not None:
        parts.append(f"{enr_edit_count} prior edits")
    if age_days is not None:
        parts.append(f"account age {age_days} days")
    return ", ".join(parts) if parts else "unknown"


class Classifier:
    def __init__(self, store: Store, client: OllamaClient | None = None) -> None:
        self.store = store
        self.client = client or OllamaClient(LlmConfig())

    def classify(self, cand: CascadeResult) -> tuple[str | None, float | None, bool]:
        """Run one classification. Returns (category, confidence, valid)."""
        edit = cand.edit
        enr = cand.enrichment
        rendered = render(
            title=edit.title,
            editor=edit.editor,
            org=enr.ip_org,
            editor_history=_editor_history(
                enr.editor_edit_count, enr.editor_account_age_days, edit.editor_is_anon
            ),
            edit_comment=edit.comment,
            removed_text=enr.removed_text,
            added_text=enr.added_text,
        )
        try:
            raw = self.client.generate(rendered.text)
        except Exception as e:
            log.warning("LLM call failed rev_id=%s: %s", edit.rev_id, e)
            record_llm_run(
                self.store,
                rev_id=edit.rev_id,
                prompt_version=rendered.version,
                model=self.client.config.model,
                prompt_hash=rendered.prompt_hash,
                raw_output=f"<error: {e}>",
                category=None,
                confidence=None,
                removed_topic=None,
                legitimate_explanation=None,
                evidence_spans=None,
                valid=False,
            )
            return None, None, False

        verdict, valid, reason = parse_verdict(raw, enr.removed_text)
        if not valid:
            log.info("invalid verdict rev_id=%s reason=%s", edit.rev_id, reason)

        record_llm_run(
            self.store,
            rev_id=edit.rev_id,
            prompt_version=rendered.version,
            model=self.client.config.model,
            prompt_hash=rendered.prompt_hash,
            raw_output=raw,
            category=verdict.category if verdict else None,
            confidence=verdict.confidence if verdict else None,
            removed_topic=verdict.removed_topic if verdict else None,
            legitimate_explanation=verdict.legitimate_explanation if verdict else None,
            evidence_spans=json.dumps(verdict.evidence_spans) if verdict else None,
            valid=valid,
        )
        if not verdict:
            return None, None, False
        return verdict.category, verdict.confidence, valid

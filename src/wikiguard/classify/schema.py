"""Parse + validate LLM output.

Two layers of defense against hallucination:
  1. Pydantic validates the JSON shape and field types.
  2. We assert every `evidence_span` is a literal substring of the removed
     text the model was shown. Models that confabulate quotes lose this check.

`parse_verdict` returns (verdict, valid: bool). A False valid flag means the
model produced JSON of the right shape, but the evidence_spans or category
didn't pass post-validation. We still store the row in `llm_runs` for the
audit trail, just with `valid=False`.
"""

from __future__ import annotations

import json
import logging

from pydantic import ValidationError

from ..store.models import VERDICT_CATEGORIES, Verdict

log = logging.getLogger(__name__)


def parse_verdict(raw: str, removed_text: str) -> tuple[Verdict | None, bool, str]:
    """Returns (verdict_or_none, is_valid, reason_if_invalid)."""
    if not raw.strip():
        return None, False, "empty response"

    json_blob = _extract_json(raw)
    if json_blob is None:
        return None, False, "no JSON object found"

    try:
        data = json.loads(json_blob)
    except json.JSONDecodeError as e:
        return None, False, f"json decode: {e}"

    try:
        v = Verdict(**data)
    except ValidationError as e:
        return None, False, f"schema validation: {e.errors()[:1]}"

    if v.category not in VERDICT_CATEGORIES:
        return v, False, f"unknown category: {v.category}"

    for span in v.evidence_spans:
        if span and span not in removed_text:
            return v, False, f"hallucinated evidence span: {span[:60]!r}"

    return v, True, ""


def _extract_json(raw: str) -> str | None:
    """Be forgiving: some models wrap JSON in ```json blocks or add prose."""
    s = raw.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[-1]
        if s.endswith("```"):
            s = s[: -3]
    # Greedy match of the outermost {...}
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    return s[start : end + 1]

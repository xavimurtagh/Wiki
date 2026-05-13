import json

from wikiguard.classify.schema import parse_verdict

REMOVED = "The CEO was indicted on fraud charges in 2024."


def _payload(**overrides):
    base = {
        "legitimate_explanation": "Could be undue weight given recent BLP policy.",
        "category": "sourced_criticism_removal",
        "removed_topic": "criminal indictment",
        "evidence_spans": ["indicted on fraud charges"],
        "confidence": 0.8,
    }
    base.update(overrides)
    return json.dumps(base)


def test_valid_verdict():
    v, valid, reason = parse_verdict(_payload(), REMOVED)
    assert valid, reason
    assert v.category == "sourced_criticism_removal"
    assert v.confidence == 0.8


def test_hallucinated_span_fails():
    v, valid, reason = parse_verdict(
        _payload(evidence_spans=["this text does not appear anywhere"]), REMOVED
    )
    assert v is not None
    assert not valid
    assert "hallucinated" in reason


def test_unknown_category_fails():
    v, valid, reason = parse_verdict(_payload(category="totally_made_up"), REMOVED)
    assert v is not None and not valid


def test_empty_response():
    v, valid, _ = parse_verdict("", REMOVED)
    assert v is None and not valid


def test_strips_markdown_fence():
    fenced = "```json\n" + _payload() + "\n```"
    v, valid, reason = parse_verdict(fenced, REMOVED)
    assert valid, reason


def test_extracts_when_model_adds_prose():
    noisy = "Here is the result.\n" + _payload() + "\nLet me know if you need more."
    v, valid, _ = parse_verdict(noisy, REMOVED)
    assert valid


def test_empty_evidence_spans_allowed():
    v, valid, reason = parse_verdict(_payload(evidence_spans=[]), REMOVED)
    assert valid, reason

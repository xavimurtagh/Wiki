from datetime import UTC, datetime

from wikiguard.filter.rules import (
    has_meaningful_removal,
    is_in_namespace,
    is_non_bot_non_minor,
    is_suspicious_editor_profile,
    liftwing_flags,
)
from wikiguard.store.models import EditRecord


def _edit(byte_delta: int, new_length: int | None = 10_000, **kwargs) -> EditRecord:
    base = dict(
        rev_id=1, parent_rev_id=0, wiki="enwiki", title="X", page_id=1,
        namespace=0, timestamp=datetime.now(UTC), editor="alice",
        editor_is_anon=False, editor_is_bot=False, is_minor=False,
        byte_delta=byte_delta, new_length=new_length, comment="",
    )
    base.update(kwargs)
    return EditRecord(**base)


def test_namespace():
    assert is_in_namespace(_edit(0), 0)
    assert not is_in_namespace(_edit(0, namespace=3), 0)


def test_bot_minor_excluded():
    assert is_non_bot_non_minor(_edit(0))
    assert not is_non_bot_non_minor(_edit(0, editor_is_bot=True))
    assert not is_non_bot_non_minor(_edit(0, is_minor=True))


def test_meaningful_removal_by_bytes():
    assert has_meaningful_removal(_edit(-300, new_length=20_000))
    assert not has_meaningful_removal(_edit(-100, new_length=20_000))


def test_meaningful_removal_by_ratio():
    # 50-byte removal from a 300-byte article is >15%
    assert has_meaningful_removal(_edit(-50, new_length=250))
    assert not has_meaningful_removal(_edit(-50, new_length=10_000))


def test_addition_not_a_removal():
    assert not has_meaningful_removal(_edit(500, new_length=20_000))


def test_suspicious_editor_profile_anon():
    assert is_suspicious_editor_profile(True, None, None)


def test_suspicious_editor_profile_new_account():
    assert is_suspicious_editor_profile(False, 10, 5)
    assert not is_suspicious_editor_profile(False, 5000, 1000)


def test_liftwing_flags():
    assert liftwing_flags(0.7, None, None)
    assert liftwing_flags(None, 0.2, None)
    assert liftwing_flags(None, None, 0.8)
    assert not liftwing_flags(0.1, 0.9, 0.1)
    assert not liftwing_flags(None, None, None)

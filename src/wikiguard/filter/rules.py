"""Pure predicate functions used by the cascade.

Kept separate from `cascade.py` so each rule is independently testable. Each
rule receives whatever it needs (EditRecord + optional enrichment) and returns
a boolean. They never raise — failure to compute is treated as 'no signal'.
"""

from __future__ import annotations

from ..store.models import EditRecord


def is_in_namespace(edit: EditRecord, namespace: int = 0) -> bool:
    return edit.namespace == namespace


def is_non_bot_non_minor(edit: EditRecord) -> bool:
    return not edit.editor_is_bot and not edit.is_minor


def has_meaningful_removal(edit: EditRecord, min_bytes: int = 200, min_ratio: float = 0.15) -> bool:
    """Net byte loss either large in absolute terms or relative to article size.

    `byte_delta` is new_length - old_length, so a removal is negative.
    """
    if edit.byte_delta >= 0:
        return False
    removed = -edit.byte_delta
    if removed >= min_bytes:
        return True
    if edit.new_length is None:
        return False
    old_length = edit.new_length + removed  # reconstruct
    if old_length <= 0:
        return False
    return (removed / old_length) >= min_ratio


def is_suspicious_editor_profile(
    is_anon: bool,
    edit_count: int | None,
    account_age_days: int | None,
    *,
    new_account_age_days: int = 30,
    new_account_edit_count: int = 100,
) -> bool:
    if is_anon:
        return True
    if edit_count is None or account_age_days is None:
        return False
    return account_age_days < new_account_age_days and edit_count < new_account_edit_count


def liftwing_flags(
    damaging: float | None,
    goodfaith: float | None,
    revertrisk: float | None,
    *,
    damaging_threshold: float = 0.5,
    goodfaith_threshold: float = 0.4,
    revertrisk_threshold: float = 0.6,
) -> bool:
    return any(
        [
            damaging is not None and damaging > damaging_threshold,
            goodfaith is not None and goodfaith < goodfaith_threshold,
            revertrisk is not None and revertrisk > revertrisk_threshold,
        ]
    )

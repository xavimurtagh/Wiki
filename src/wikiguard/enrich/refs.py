"""Citation deletion detection.

Wikipedia citations are wrapped in `<ref>` tags. The presence of one in the
*removed* text and its absence from the *added* text on the same edit is a
strong signal that sourced content was suppressed rather than rephrased.

We additionally count *named* references (`<ref name="foo">`) — removing a
named ref while leaving its later reuses dangling is a particularly hot signal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_REF_OPEN_RE = re.compile(r"<ref(\s[^>]*)?>", re.IGNORECASE)
_REF_NAMED_RE = re.compile(r'<ref\s+[^>]*name\s*=\s*"?([^">/\s]+)"?', re.IGNORECASE)


@dataclass
class RefDelta:
    refs_before: int
    refs_after: int
    named_removed: list[str]

    @property
    def net_refs_removed(self) -> int:
        return max(0, self.refs_before - self.refs_after)


def analyze(removed_text: str, added_text: str) -> RefDelta:
    refs_before = len(_REF_OPEN_RE.findall(removed_text))
    refs_after = len(_REF_OPEN_RE.findall(added_text))
    names_before = set(_REF_NAMED_RE.findall(removed_text))
    names_after = set(_REF_NAMED_RE.findall(added_text))
    named_removed = sorted(names_before - names_after)
    return RefDelta(refs_before=refs_before, refs_after=refs_after, named_removed=named_removed)

"""Load and normalize the watchlist YAML.

Title canonicalization on Wikipedia: spaces ↔ underscores, first letter capitalized.
The EventStreams feed gives titles with spaces; we store both forms so lookups
work regardless of caller convention.
"""

from __future__ import annotations

from pathlib import Path

import yaml

DEFAULT_PATH = Path("config/watchlist.yaml")


def canonical(title: str) -> str:
    """Match Wikipedia's title normalization rules (used in comparisons)."""
    t = title.strip().replace("_", " ")
    if not t:
        return t
    return t[0].upper() + t[1:]


class Watchlist:
    def __init__(self, titles: set[str], buckets: dict[str, list[str]]):
        self._titles = {canonical(t) for t in titles}
        self.buckets = buckets

    def __contains__(self, title: str) -> bool:
        return canonical(title) in self._titles

    def __len__(self) -> int:
        return len(self._titles)

    def all_titles(self) -> list[str]:
        return sorted(self._titles)

    @classmethod
    def load(cls, path: Path | str = DEFAULT_PATH) -> Watchlist:
        data = yaml.safe_load(Path(path).read_text())
        buckets: dict[str, list[str]] = {}
        titles: set[str] = set()
        for bucket, items in (data.get("buckets") or {}).items():
            buckets[bucket] = list(items or [])
            titles.update(buckets[bucket])
        return cls(titles, buckets)

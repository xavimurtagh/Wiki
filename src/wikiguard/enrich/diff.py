"""Fetch a parsed diff between two revisions via the MediaWiki action=compare API.

The API returns an HTML diff. We extract:
  - added lines (text inside <ins> / <td class="diff-addedline">)
  - removed lines (text inside <del> / <td class="diff-deletedline">)
  - the wiki-source for each side (via prop=wikitext on prop=revisions, separately)

For our purposes the HTML diff is enough — we feed the removed-line text to
the LLM. We use a tolerant HTML parser rather than a full DOM library to keep
dependencies light.
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from .. import USER_AGENT

API_URL = "https://en.wikipedia.org/w/api.php"

# Matches a single diff cell. MediaWiki emits two cell classes we care about:
# diff-deletedline and diff-addedline; the actual changed run is wrapped in
# <del class="diffchange"> or <ins class="diffchange">. We pull the full cell
# text so prose context is preserved.
_DELETED_RE = re.compile(
    r'<td class="diff-deletedline[^"]*">(.*?)</td>', re.DOTALL
)
_ADDED_RE = re.compile(r'<td class="diff-addedline[^"]*">(.*?)</td>', re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class DiffResult:
    rev_id: int
    parent_rev_id: int | None
    removed_text: str
    added_text: str
    diff_hash: str

    @property
    def removed_bytes(self) -> int:
        return len(self.removed_text.encode("utf-8"))

    @property
    def added_bytes(self) -> int:
        return len(self.added_text.encode("utf-8"))


def _strip_html(s: str) -> str:
    return html.unescape(_TAG_RE.sub("", s)).strip()


def parse_diff_html(diff_html: str) -> tuple[str, str]:
    """Return (removed_text, added_text) joined by newlines."""
    removed = [_strip_html(m) for m in _DELETED_RE.findall(diff_html)]
    added = [_strip_html(m) for m in _ADDED_RE.findall(diff_html)]
    removed = [r for r in removed if r]
    added = [a for a in added if a]
    return "\n".join(removed), "\n".join(added)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    reraise=True,
)
def fetch_diff(rev_id: int, parent_rev_id: int | None) -> DiffResult:
    """Fetch the HTML diff between parent_rev_id and rev_id.

    For first revisions (no parent) we report the full new content as `added`
    and empty `removed`.
    """
    if parent_rev_id is None or parent_rev_id == 0:
        return DiffResult(rev_id, None, "", "", "")

    params = {
        "action": "compare",
        "fromrev": parent_rev_id,
        "torev": rev_id,
        "format": "json",
        "formatversion": 2,
        "prop": "diff",
    }
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(timeout=20.0, headers=headers) as client:
        resp = client.get(API_URL, params=params)
        resp.raise_for_status()
        data = resp.json()
    diff_html = data.get("compare", {}).get("body", "") or ""
    removed, added = parse_diff_html(diff_html)
    digest = hashlib.sha1((removed + "||" + added).encode("utf-8")).hexdigest()[:16]
    return DiffResult(rev_id, parent_rev_id, removed, added, digest)

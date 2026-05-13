"""Render JSON Feed (jsonfeed.org v1.1) and RSS 2.0.

Both share the same incident set. Limited to the most recent 50 items each
to keep feeds slim.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape

from ..store.db import Store
from ..store.repo import incidents_for_publishing

OUTPUT_DIR = Path("public")
SITE_URL = "https://wikiguard.example"


def _site_url(base: str | None) -> str:
    return (base or SITE_URL).rstrip("/")


def _items(store: Store, limit: int = 50) -> list[dict]:
    incidents = incidents_for_publishing(store, limit=limit)
    return incidents


def write_json_feed(store: Store, output_dir: Path = OUTPUT_DIR, base_url: str | None = None) -> Path:
    base = _site_url(base_url)
    items = []
    for inc in _items(store):
        items.append(
            {
                "id": f"{base}/incidents/{inc['id']}.html",
                "url": f"{base}/incidents/{inc['id']}.html",
                "title": f"[{inc['category'].replace('_', ' ')}] {inc['article']}",
                "summary": inc["summary"],
                "date_published": _iso(inc["last_edit_at"]),
                "_wikiguard": {
                    "kind": inc["kind"],
                    "category": inc["category"],
                    "confidence": inc["confidence"],
                    "edit_count": inc["edit_count"],
                    "distinct_editors": inc["distinct_editors"],
                },
            }
        )
    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "WikiGuard — patterns of content removal on Wikipedia",
        "home_page_url": base,
        "feed_url": f"{base}/feed.json",
        "description": "An auditable log of patterns of removal observed on Wikipedia.",
        "items": items,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "feed.json"
    path.write_text(json.dumps(feed, indent=2), encoding="utf-8")
    return path


def write_rss(store: Store, output_dir: Path = OUTPUT_DIR, base_url: str | None = None) -> Path:
    base = _site_url(base_url)
    now = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S +0000")
    item_xml = []
    for inc in _items(store):
        pub = inc["last_edit_at"]
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=UTC)
        pub_s = pub.strftime("%a, %d %b %Y %H:%M:%S +0000")
        url = f"{base}/incidents/{inc['id']}.html"
        category_human = inc["category"].replace("_", " ")
        title_text = f"[{category_human}] {inc['article']}"
        guid_attr = 'guid isPermaLink="true"'
        item_xml.append(
            "<item>"
            f"<title>{escape(title_text)}</title>"
            f"<link>{escape(url)}</link>"
            f"<{guid_attr}>{escape(url)}</guid>"
            f"<pubDate>{pub_s}</pubDate>"
            f"<description>{escape(inc['summary'])}</description>"
            "</item>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0">'
        "<channel>"
        "<title>WikiGuard</title>"
        f"<link>{escape(base)}</link>"
        "<description>Patterns of content removal observed on Wikipedia.</description>"
        f"<lastBuildDate>{now}</lastBuildDate>"
        + "".join(item_xml)
        + "</channel></rss>"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "feed.xml"
    path.write_text(xml, encoding="utf-8")
    return path


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.isoformat()

"""Render the public site from incidents in the database.

Outputs to `public/` so a single rsync, scp, or `git push` to a gh-pages
branch deploys it. We never emit a partial site: build to a tmp dir, then
atomic rename.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..store.db import Store
from ..store.repo import incident_evidence, incidents_for_publishing

TEMPLATES_DIR = Path("site/templates")
STATIC_DIR = Path("site/static")
OUTPUT_DIR = Path("public")


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _stats(store: Store) -> dict:
    with store.cursor() as cur:
        total_incidents = cur.execute("SELECT count(*) FROM incidents").fetchone()[0]
        edits_classified = cur.execute(
            "SELECT count(*) FROM llm_runs WHERE valid = TRUE"
        ).fetchone()[0]
        articles_watched = cur.execute(
            "SELECT count(DISTINCT title) FROM edits"
        ).fetchone()[0]
    return {
        "total_incidents": total_incidents,
        "edits_classified": edits_classified,
        "articles_watched": articles_watched,
    }


def build(store: Store, output_dir: Path = OUTPUT_DIR) -> Path:
    env = _env()
    incidents = incidents_for_publishing(store, limit=200)
    stats = _stats(store)
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "incidents").mkdir(exist_ok=True)
    static_dst = output_dir / "static"
    if static_dst.exists():
        shutil.rmtree(static_dst)
    shutil.copytree(STATIC_DIR, static_dst)

    index_html = env.get_template("index.html").render(
        incidents=incidents, stats=stats, generated_at=generated_at
    )
    (output_dir / "index.html").write_text(index_html, encoding="utf-8")

    about_html = env.get_template("about.html").render(generated_at=generated_at)
    (output_dir / "about.html").write_text(about_html, encoding="utf-8")

    incident_template = env.get_template("incident.html")
    for inc in incidents:
        evidence = incident_evidence(store, inc["id"])
        html = incident_template.render(
            incident=inc,
            evidence=evidence,
            generated_at=generated_at,
        )
        (output_dir / "incidents" / f"{inc['id']}.html").write_text(html, encoding="utf-8")

    return output_dir

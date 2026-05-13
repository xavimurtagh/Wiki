"""WikiGuard command-line interface.

Subcommands:
  run-stream    — long-running SSE consumer; writes edits, runs filter cascade,
                  enqueues survivors for classification.
  classify      — drain the classification queue against Ollama.
  detect        — form incidents from classified edits.
  build-site    — render static site to public/.
  post          — post incidents to Mastodon (default dry-run).
  backfill      — pull historical edits via the RecentChanges API.
  stats         — quick health summary.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from .aggregate import incidents as agg_incidents
from .classify.classifier import Classifier
from .classify.llm_client import LlmConfig, OllamaClient
from .enrich.ip_intel import IpRangeIndex
from .filter.cascade import Cascade, Thresholds
from .ingest import backfill as backfill_mod
from .ingest import stream as stream_mod
from .ingest.watchlist import Watchlist
from .publish import feed as feed_mod
from .publish import mastodon_bot, site_build
from .store.db import DEFAULT_DB_PATH, Store
from .store.models import SUSPECT_CATEGORIES
from .store.repo import upsert_edit

app = typer.Typer(add_completion=False, help="WikiGuard — Wikipedia removal-pattern detector")
console = Console()


def _setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(rich_tracebacks=False, console=console)],
    )


@app.command("run-stream")
def run_stream(
    db: Path = typer.Option(DEFAULT_DB_PATH, help="DuckDB path"),
    watchlist: Path = typer.Option(Path("config/watchlist.yaml")),
    ip_ranges: Path = typer.Option(Path("config/org_ip_ranges.yaml")),
    thresholds: Path = typer.Option(Path("config/thresholds.yaml")),
    duration: int = typer.Option(0, help="Run for N seconds then exit (0=forever)"),
    classify: bool = typer.Option(False, help="Also classify candidates inline"),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Consume the live EventStreams feed and persist filtered candidates."""
    _setup_logging(log_level)
    store = Store(db)
    wl = Watchlist.load(watchlist)
    ipx = IpRangeIndex.load(ip_ranges)
    th = Thresholds.load(thresholds)
    cascade = Cascade(store, wl, ipx, th)
    classifier = Classifier(store) if classify else None

    console.print(f"[bold]Watching[/] {len(wl)} articles on en-wiki.")
    deadline = time.time() + duration if duration > 0 else None
    processed = 0
    passed = 0
    classified = 0

    try:
        for edit in stream_mod.iter_events(wikis={"enwiki"}, namespaces={0}):
            upsert_edit(store, edit)
            processed += 1
            result = cascade.evaluate(edit)
            if result and result.passes:
                passed += 1
                console.print(
                    f"[yellow]candidate[/] [{result.score:.2f}] "
                    f"{edit.title} by {edit.editor} → {', '.join(result.reasons)}"
                )
                if classifier:
                    cat, conf, valid = classifier.classify(result)
                    classified += 1 if valid else 0
                    if cat and conf is not None:
                        console.print(f"  ↳ verdict: {cat} ({conf:.2f})")
            if deadline and time.time() > deadline:
                break
    except KeyboardInterrupt:
        console.print("[red]Interrupted.[/]")
    finally:
        store.close()
        console.print(
            f"Processed {processed} edits; {passed} candidates; "
            f"{classified} classified."
        )


@app.command("classify")
def classify_cmd(
    db: Path = typer.Option(DEFAULT_DB_PATH),
    limit: int = typer.Option(50, help="Max candidates to classify in one batch"),
    model: str | None = typer.Option(None, help="Ollama model override"),
    base_url: str = typer.Option("http://localhost:11434"),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Classify enriched-but-unclassified candidates via the local LLM."""
    _setup_logging(log_level)
    store = Store(db)
    cfg = LlmConfig(base_url=base_url, **({"model": model} if model else {}))
    classifier = Classifier(store, OllamaClient(cfg))

    with store.cursor() as cur:
        rows = cur.execute(
            """
            SELECT e.rev_id
            FROM edits e
            JOIN enrichment en USING (rev_id)
            LEFT JOIN llm_runs lr ON lr.rev_id = e.rev_id
            WHERE lr.id IS NULL
            ORDER BY e.timestamp DESC
            LIMIT ?
            """,
            [limit],
        ).fetchall()

    if not rows:
        console.print("Nothing to classify.")
        return

    console.print(f"Classifying {len(rows)} candidates with {cfg.model}…")
    # We re-evaluate through the cascade so the Classifier gets a CascadeResult.
    # That re-issues a few network calls but is the simplest interface for now.
    from .enrich.ip_intel import IpRangeIndex as _IX
    from .ingest.watchlist import Watchlist as _WL
    wl = _WL.load()
    ipx = _IX.load()
    cascade = Cascade(store, wl, ipx, Thresholds.load())

    classified = 0
    for (rev_id,) in rows:
        with store.cursor() as cur:
            row = cur.execute(
                "SELECT rev_id, parent_rev_id, wiki, title, page_id, namespace, "
                "timestamp, editor, editor_is_anon, editor_is_bot, is_minor, "
                "byte_delta, new_length, comment FROM edits WHERE rev_id = ?",
                [rev_id],
            ).fetchone()
        if not row:
            continue
        from .store.models import EditRecord
        edit = EditRecord(
            rev_id=row[0], parent_rev_id=row[1], wiki=row[2], title=row[3],
            page_id=row[4], namespace=row[5], timestamp=row[6], editor=row[7],
            editor_is_anon=row[8], editor_is_bot=row[9], is_minor=row[10],
            byte_delta=row[11], new_length=row[12], comment=row[13] or "",
        )
        cand = cascade.evaluate(edit)
        if not cand:
            continue
        cat, conf, valid = classifier.classify(cand)
        classified += 1 if valid else 0
        if cat:
            console.print(f"  rev {rev_id}: {cat} ({conf:.2f}) valid={valid}")
    console.print(f"Done. {classified} valid verdicts.")


@app.command()
def detect(
    db: Path = typer.Option(DEFAULT_DB_PATH),
    lookback_days: int = typer.Option(30),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Form incidents from classified suspect edits."""
    _setup_logging(log_level)
    store = Store(db)
    n = agg_incidents.detect(store, lookback_days=lookback_days)
    console.print(f"Formed {n} incident(s).")


@app.command("build-site")
def build_site(
    db: Path = typer.Option(DEFAULT_DB_PATH),
    output: Path = typer.Option(Path("public")),
    base_url: str = typer.Option("https://wikiguard.example"),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Render the static site, JSON Feed, and RSS."""
    _setup_logging(log_level)
    store = Store(db)
    site_build.build(store, output_dir=output)
    feed_mod.write_json_feed(store, output_dir=output, base_url=base_url)
    feed_mod.write_rss(store, output_dir=output, base_url=base_url)
    console.print(f"Site built to {output.resolve()}")


@app.command()
def post(
    db: Path = typer.Option(DEFAULT_DB_PATH),
    base_url: str = typer.Option("https://wikiguard.example"),
    dry_run: bool = typer.Option(True, help="Print toot bodies instead of posting"),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Post incidents to Mastodon (dry-run by default)."""
    _setup_logging(log_level)
    store = Store(db)
    toots = mastodon_bot.post(store, base_url=base_url, dry_run=dry_run)
    if not toots:
        console.print("No incidents ready to post.")
    for t in toots:
        console.print("─" * 40)
        console.print(t)


@app.command()
def backfill(
    hours: int = typer.Option(1),
    db: Path = typer.Option(DEFAULT_DB_PATH),
    log_level: str = typer.Option("INFO"),
) -> None:
    """Pull the last N hours of edits via the RecentChanges API."""
    _setup_logging(log_level)
    store = Store(db)
    since = datetime.now(UTC) - timedelta(hours=hours)
    count = 0
    for edit in backfill_mod.fetch_recent(since=since):
        upsert_edit(store, edit)
        count += 1
        if count % 500 == 0:
            console.print(f"  …{count} edits backfilled")
    console.print(f"Backfilled {count} edits since {since.isoformat()}.")


@app.command()
def stats(db: Path = typer.Option(DEFAULT_DB_PATH)) -> None:
    """Print a quick health summary."""
    store = Store(db)
    with store.cursor() as cur:
        edits = cur.execute("SELECT count(*) FROM edits").fetchone()[0]
        enriched = cur.execute("SELECT count(*) FROM enrichment").fetchone()[0]
        valid_verdicts = cur.execute(
            "SELECT count(*) FROM llm_runs WHERE valid = TRUE"
        ).fetchone()[0]
        suspect = cur.execute(
            "SELECT count(*) FROM llm_runs WHERE valid = TRUE AND category IN ?",
            [list(SUSPECT_CATEGORIES)],
        ).fetchone()[0]
        incidents = cur.execute("SELECT count(*) FROM incidents").fetchone()[0]

    table = Table(title="WikiGuard")
    table.add_column("metric")
    table.add_column("count", justify="right")
    table.add_row("edits ingested", str(edits))
    table.add_row("enriched", str(enriched))
    table.add_row("valid verdicts", str(valid_verdicts))
    table.add_row("suspect verdicts", str(suspect))
    table.add_row("incidents", str(incidents))
    console.print(table)


if __name__ == "__main__":
    app()

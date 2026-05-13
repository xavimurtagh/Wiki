# WikiGuard

**A local-first detector for covert content removal on Wikipedia.**

Wikipedia is openly editable, which means it is also openly *un*-editable: paid PR firms, state-aligned accounts, single-purpose accounts, and conflicted insiders quietly remove sourced material. Obvious vandalism is caught by ClueBot NG and the Lift Wing damaging-edit model. The *subtle* censorship — the kind that shapes public perception — is not.

WikiGuard watches a curated set of high-impact articles, classifies suspect diffs with a local 7B-parameter language model, aggregates patterns over days and weeks, and publishes evidence to a static site with a JSON Feed, RSS, and optional Mastodon bot. Every published claim links back to the exact diff on Wikipedia.

This is **not** an accusation engine. The model is required to write a *steelman* of the legitimate-edit interpretation before classifying. Every evidence quote must be a literal substring of the diff. The Mastodon bot only posts incidents with at least three edits, two distinct editors, and 75% model confidence.

## What it watches for

Five recurring patterns of suppression:

1. **Anonymous insider scrubbing** — edits from an organizational IP range removing embarrassing-but-sourced material about that organization.
2. **Paid editing campaigns** — undisclosed agency accounts sanitizing corporate and BLP articles.
3. **State-aligned narrative shaping** — congressional staff, the "Pravda Network," state-trained admins on contested topics.
4. **Edit-war attrition** — sourced material reverted under procedural rationales faster than consensus can rebuild.
5. **Slow byte erosion** — a section loses 30% of its sourced content over months through dozens of small edits.

See [the methodology essay](./site/templates/about.html) for the full description.

## Architecture

```
EventStreams SSE  ─▶  filter cascade  ─▶  enrichment  ─▶  local LLM  ─▶  aggregation  ─▶  static site + feed + Mastodon
(150K edits/day)      (~500/day)           (diff, refs,    (Qwen2.5-7B)    (incidents)
                                            Lift Wing,
                                            IP intel)
```

Storage is a single DuckDB file. The site is regenerated every 30 minutes by GitHub Actions and deployed to GitHub Pages.

## Requirements

- Python 3.11+
- An 8 GB+ GPU (or Apple Silicon) running [Ollama](https://ollama.ai)
- ~5 GB of disk for the LLM weights and a small DuckDB

```bash
# install
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# pull the model
ollama pull qwen2.5:7b-instruct-q4_K_M

# run end-to-end
wikiguard run-stream --duration 600   # 10 minutes of live ingest
wikiguard classify                     # classify what was caught
wikiguard detect                       # form incidents
wikiguard build-site                   # render public/
python -m http.server -d public 8000   # browse at localhost:8000
```

## CLI reference

```
wikiguard run-stream     # live SSE consumer + filter cascade
wikiguard backfill       # pull recent edits via RecentChanges API
wikiguard classify       # local LLM verdicts on enriched candidates
wikiguard detect         # form patterns/incidents
wikiguard build-site     # render static site + feeds
wikiguard post           # post to Mastodon (dry-run default)
wikiguard stats          # health summary
```

## Configuration

- `config/watchlist.yaml` — articles to watch, grouped by topic bucket.
- `config/org_ip_ranges.yaml` — curated CIDR → organization map, with `last_verified` dates.
- `config/thresholds.yaml` — filter and scoring thresholds; versioned in git.
- `prompts/classify_removal_v1.txt` — the LLM prompt; bump the version on every meaningful change.

## Defamation, ethics, and ToS

- WikiGuard is **read-only**. It must never edit Wikipedia. Register it under WP:Bot policy as a research tool.
- WikiGuard never infers real-world identities from IPs. Only already-public Wikipedia usernames and organizational tags appear in published findings.
- Set a descriptive User-Agent with a contact email in `src/wikiguard/__init__.py` before deploying.
- The Mastodon bot defaults to `--dry-run`. Run it manually for the first two weeks and review every toot before flipping to live.
- The framing is always "patterns of removal observed", never "censorship by X".

## License

- Source code: **AGPL-3.0-or-later**
- Findings on the public site: **CC-BY-4.0**

## Development

```bash
pytest                  # run the suite
ruff check src tests    # lint
ruff format src tests   # format
```

The tests are deterministic; no network calls. See `tests/` for what each module guarantees.

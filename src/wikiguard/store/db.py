"""DuckDB connection and schema migrations.

DuckDB chosen because incident formation joins (per-article rollups, time-windowed
revert chains, editor co-occurrence) are analytics queries; a columnar engine
handles them in milliseconds at the scales we expect (~10M edits/year for
en-wiki watchlist coverage). A single file is operationally trivial.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

DEFAULT_DB_PATH = Path("data/wikiguard.duckdb")

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS edits (
        rev_id           BIGINT PRIMARY KEY,
        parent_rev_id    BIGINT,
        wiki             VARCHAR NOT NULL,
        title            VARCHAR NOT NULL,
        page_id          BIGINT,
        namespace        INTEGER,
        timestamp        TIMESTAMP NOT NULL,
        editor           VARCHAR NOT NULL,
        editor_is_anon   BOOLEAN NOT NULL,
        editor_is_bot    BOOLEAN NOT NULL,
        is_minor         BOOLEAN NOT NULL,
        byte_delta       INTEGER NOT NULL,
        new_length       INTEGER,
        comment          VARCHAR,
        ingested_at      TIMESTAMP DEFAULT current_timestamp
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_edits_title ON edits(title)",
    "CREATE INDEX IF NOT EXISTS idx_edits_editor ON edits(editor)",
    "CREATE INDEX IF NOT EXISTS idx_edits_timestamp ON edits(timestamp)",
    """
    CREATE TABLE IF NOT EXISTS enrichment (
        rev_id               BIGINT PRIMARY KEY,
        ref_count_before     INTEGER,
        ref_count_after      INTEGER,
        named_refs_removed   INTEGER,
        removed_text         VARCHAR,
        added_text           VARCHAR,
        diff_hash            VARCHAR,
        liftwing_damaging    DOUBLE,
        liftwing_goodfaith   DOUBLE,
        liftwing_revertrisk  DOUBLE,
        ip_org               VARCHAR,
        ip_org_confidence    VARCHAR,
        editor_edit_count    INTEGER,
        editor_account_age_days INTEGER,
        reverts_rev_id       BIGINT,
        reverted_by_rev_id   BIGINT,
        enriched_at          TIMESTAMP DEFAULT current_timestamp,
        FOREIGN KEY (rev_id) REFERENCES edits(rev_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS llm_runs (
        id              BIGINT PRIMARY KEY,
        rev_id          BIGINT NOT NULL,
        prompt_version  VARCHAR NOT NULL,
        model           VARCHAR NOT NULL,
        prompt_hash     VARCHAR NOT NULL,
        raw_output      VARCHAR NOT NULL,
        category        VARCHAR,
        confidence      DOUBLE,
        removed_topic   VARCHAR,
        legitimate_explanation VARCHAR,
        evidence_spans  VARCHAR,
        ran_at          TIMESTAMP DEFAULT current_timestamp,
        valid           BOOLEAN NOT NULL,
        FOREIGN KEY (rev_id) REFERENCES edits(rev_id)
    )
    """,
    "CREATE SEQUENCE IF NOT EXISTS llm_runs_seq START 1",
    """
    CREATE TABLE IF NOT EXISTS incidents (
        id               VARCHAR PRIMARY KEY,
        kind             VARCHAR NOT NULL,
        article          VARCHAR NOT NULL,
        topic_hash       VARCHAR NOT NULL,
        category         VARCHAR NOT NULL,
        confidence       DOUBLE NOT NULL,
        edit_count       INTEGER NOT NULL,
        distinct_editors INTEGER NOT NULL,
        first_edit_at    TIMESTAMP NOT NULL,
        last_edit_at     TIMESTAMP NOT NULL,
        summary          VARCHAR,
        published        BOOLEAN DEFAULT FALSE,
        created_at       TIMESTAMP DEFAULT current_timestamp
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS incident_edits (
        incident_id  VARCHAR NOT NULL,
        rev_id       BIGINT NOT NULL,
        PRIMARY KEY (incident_id, rev_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ip_cache (
        ip          VARCHAR PRIMARY KEY,
        org         VARCHAR,
        confidence  VARCHAR,
        cached_at   TIMESTAMP DEFAULT current_timestamp
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS editor_cache (
        editor          VARCHAR PRIMARY KEY,
        edit_count      INTEGER,
        registration    TIMESTAMP,
        cached_at       TIMESTAMP DEFAULT current_timestamp
    )
    """,
]


class Store:
    """Thread-safe wrapper around a single DuckDB connection.

    DuckDB allows one writer at a time. We serialize writes through a lock and
    let reads use the same connection (DuckDB MVCC handles concurrent reads
    against the same connection in practice for our workload).
    """

    def __init__(self, path: Path | str = DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = duckdb.connect(str(self.path))
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            for stmt in SCHEMA:
                self._conn.execute(stmt)

    @contextmanager
    def cursor(self) -> Iterator[duckdb.DuckDBPyConnection]:
        with self._lock:
            yield self._conn

    def close(self) -> None:
        with self._lock:
            self._conn.close()

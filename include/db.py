"""Thin helpers over psycopg2 for the three warehouse tiers."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, Iterable, Sequence

import psycopg2
import psycopg2.extras

from config import SQL_DIR, dsn

# A single run inserts at most a few hundred rows, so a plain INSERT with
# execute_values is plenty. Swap for COPY if the corpus grows to 100k+.
BATCH_SIZE = 500


@contextlib.contextmanager
def connect(tier: str):
    """Yield a connection with autocommit off; commit on clean exit."""
    conn = psycopg2.connect(dsn(tier))
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(tier: str, sql: str, params: Sequence[Any] | None = None) -> list[tuple]:
    with connect(tier) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            if cur.description is None:
                return []
            return cur.fetchall()


def scalar(tier: str, sql: str, params: Sequence[Any] | None = None) -> Any:
    rows = query(tier, sql, params)
    return rows[0][0] if rows else None


def execute_script(tier: str, path: Path | str) -> None:
    """Run a .sql file (idempotent DDL) against one tier."""
    sql = Path(path).read_text(encoding="utf-8")
    with connect(tier) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)


def apply_ddl() -> None:
    """Apply every DDL file in sql/ to its matching tier."""
    for tier in ("bronze", "silver", "gold"):
        script = SQL_DIR / f"{tier}_ddl.sql"
        if script.exists():
            execute_script(tier, script)


def insert_rows(
    tier: str,
    sql: str,
    rows: Iterable[Sequence[Any]],
    page_size: int = BATCH_SIZE,
) -> int:
    """Bulk insert with execute_values; returns rows written."""
    rows = list(rows)
    if not rows:
        return 0
    with connect(tier) as conn:
        with conn.cursor() as cur:
            psycopg2.extras.execute_values(
                cur, sql, rows, page_size=page_size
            )
    return len(rows)


def fetch_dicts(
    tier: str, sql: str, params: Sequence[Any] | None = None
) -> list[dict]:
    """Rows as dicts, for the aggregation stage."""
    with connect(tier) as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]


def execute(tier: str, sql: str, params: Sequence[Any] | None = None) -> int:
    """Run one statement with %s placeholders. Returns the affected row count."""
    with connect(tier) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount

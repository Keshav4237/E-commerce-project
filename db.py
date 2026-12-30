"""PostgreSQL connection pool and schema initialization using psycopg v3."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from config import settings

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

_pool: ConnectionPool | None = None


def open_pool(database_url: str | None = None) -> ConnectionPool:
    """Create and open the shared PostgreSQL connection pool."""
    global _pool
    target_url = database_url or settings.DATABASE_URL
    if _pool is not None:
        return _pool
    _pool = ConnectionPool(
        conninfo=target_url,
        min_size=settings.DB_POOL_MIN_SIZE,
        max_size=settings.DB_POOL_MAX_SIZE,
        kwargs={"row_factory": dict_row},
        open=True,
    )
    return _pool


def close_pool() -> None:
    """Close the shared PostgreSQL connection pool cleanly."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    """Return the active pool, opening it lazily if needed."""
    if _pool is None:
        return open_pool()
    return _pool


def get_db() -> Generator[psycopg.Connection, None, None]:
    """FastAPI dependency yielding a pooled PostgreSQL connection."""
    with get_pool().connection() as conn:
        yield conn


def connect_direct(database_url: str | None = None) -> psycopg.Connection:
    """Open a standalone PostgreSQL connection (used by seed scripts / CLI)."""
    return psycopg.connect(database_url or settings.DATABASE_URL, row_factory=dict_row)


def init_db(conn: psycopg.Connection | None = None) -> None:
    """Execute schema.sql to ensure all PostgreSQL tables and indexes exist."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(schema_sql)
        conn.commit()
        return

    with get_pool().connection() as pooled_conn:
        with pooled_conn.cursor() as cur:
            cur.execute(schema_sql)
        pooled_conn.commit()

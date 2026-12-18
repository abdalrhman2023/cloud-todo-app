"""Database connection helper and schema initialization for Cloud To-Do."""

from __future__ import annotations

from contextlib import contextmanager
import os
import time
from typing import Any, Iterator

from dotenv import load_dotenv
import psycopg2
from psycopg2 import OperationalError, extras

# Load .env when running locally outside Docker (Docker Compose injects env vars directly).
load_dotenv()

CREATE_TASKS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id SERIAL PRIMARY KEY,
    title VARCHAR(200) NOT NULL CHECK (length(trim(title)) > 0),
    owner VARCHAR(100) NOT NULL CHECK (length(trim(owner)) > 0),
    due_date DATE NOT NULL,
    priority VARCHAR(10) NOT NULL CHECK (priority IN ('Low', 'Medium', 'High')),
    status VARCHAR(20) NOT NULL CHECK (status IN ('To Do', 'In Progress', 'Done'))
);
"""

CREATE_INDEXES_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);",
    "CREATE INDEX IF NOT EXISTS idx_tasks_priority ON tasks (priority);",
    "CREATE INDEX IF NOT EXISTS idx_tasks_due_date ON tasks (due_date);",
    "CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks (owner);",
)


def get_db_config() -> dict[str, Any]:
    """Read PostgreSQL connection settings from environment variables."""
    return {
        "host": os.environ.get("DB_HOST", "db"),
        "port": int(os.environ.get("DB_PORT", "5432")),
        "dbname": os.environ.get("POSTGRES_DB", "todo_db"),
        "user": os.environ.get("POSTGRES_USER", "todo_user"),
        "password": os.environ.get("POSTGRES_PASSWORD", "todo_pass"),
        "connect_timeout": int(os.environ.get("DB_CONNECT_TIMEOUT", "5")),
    }


def get_connection():
    """Open a new PostgreSQL connection using environment configuration."""
    return psycopg2.connect(**get_db_config())


@contextmanager
def get_db_cursor(commit: bool = False) -> Iterator[Any]:
    """Context manager yielding a RealDictCursor and cleanly closing resources."""
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            yield cur
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(retries: int = 5, delay_seconds: float = 1.5) -> None:
    """Create the tasks table and indexes if they do not already exist."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with get_db_cursor(commit=True) as cur:
                cur.execute("SELECT pg_advisory_xact_lock(424204);")
                cur.execute(CREATE_TASKS_TABLE_SQL)
                for index_sql in CREATE_INDEXES_SQL:
                    cur.execute(index_sql)
            return
        except OperationalError as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(delay_seconds)
    if last_error is not None:
        raise last_error


def check_db_health() -> dict[str, Any]:
    """Run SELECT 1 and return database connectivity details for /health."""
    cfg = get_db_config()
    started = time.perf_counter()
    try:
        with get_db_cursor() as cur:
            cur.execute("SELECT 1 AS ok, version() AS pg_version;")
            row = cur.fetchone()
            cur.execute("SELECT COUNT(*) AS total FROM tasks;")
            count_row = cur.fetchone()
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "connected": bool(row and row["ok"] == 1),
            "status": "healthy",
            "host": cfg["host"],
            "port": cfg["port"],
            "database": cfg["dbname"],
            "latency_ms": latency_ms,
            "postgres_version": row["pg_version"].split(",")[0] if row else "Unknown",
            "task_count": int(count_row["total"]) if count_row else 0,
            "error": None,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "connected": False,
            "status": "unhealthy",
            "host": cfg["host"],
            "port": cfg["port"],
            "database": cfg["dbname"],
            "latency_ms": latency_ms,
            "postgres_version": None,
            "task_count": None,
            "error": str(exc).strip(),
        }

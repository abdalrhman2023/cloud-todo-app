"""Business logic, validation rules, overdue helpers, and PostgreSQL CRUD for tasks."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from db import get_db_cursor

VALID_PRIORITIES: tuple[str, ...] = ("Low", "Medium", "High")
VALID_STATUSES: tuple[str, ...] = ("To Do", "In Progress", "Done")

MAX_TITLE_LENGTH = 200
MAX_OWNER_LENGTH = 100
MIN_YEAR = 2000
MAX_YEAR = 2100


class ValidationError(ValueError):
    """Raised when incoming task fields fail server-side validation."""

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        message = " ".join(errors.values())
        super().__init__(message)


def parse_iso_date(raw_value: str | None) -> date | None:
    """Strictly parse a YYYY-MM-DD date string or return None if invalid."""
    if not raw_value:
        return None
    cleaned = raw_value.strip()
    if len(cleaned) != 10:
        return None
    try:
        parsed = datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None
    if not (MIN_YEAR <= parsed.year <= MAX_YEAR):
        return None
    return parsed


def validate_task_payload(
    data: dict[str, Any],
    *,
    default_status: str = "To Do",
) -> dict[str, Any]:
    """Validate and normalize create/update task form data.

    Raises ValidationError with per-field messages if any constraint fails.
    """
    errors: dict[str, str] = {}

    title = (data.get("title") or "").strip()
    owner = (data.get("owner") or "").strip()
    due_date_raw = (data.get("due_date") or "").strip()
    priority = (data.get("priority") or "").strip()
    status = (data.get("status") or default_status).strip()

    if not title:
        errors["title"] = "Task title is required and cannot be empty."
    elif len(title) > MAX_TITLE_LENGTH:
        errors["title"] = f"Task title must be {MAX_TITLE_LENGTH} characters or fewer."

    if not owner:
        errors["owner"] = "Owner name is required and cannot be empty."
    elif len(owner) > MAX_OWNER_LENGTH:
        errors["owner"] = f"Owner name must be {MAX_OWNER_LENGTH} characters or fewer."

    parsed_due_date = parse_iso_date(due_date_raw)
    if not due_date_raw:
        errors["due_date"] = "Due date is required (YYYY-MM-DD)."
    elif parsed_due_date is None:
        errors["due_date"] = (
            f"Invalid due date '{due_date_raw}'. Use a valid YYYY-MM-DD date between {MIN_YEAR} and {MAX_YEAR}."
        )

    if priority not in VALID_PRIORITIES:
        errors["priority"] = (
            f"Priority must be one of: {', '.join(VALID_PRIORITIES)}."
        )

    if status not in VALID_STATUSES:
        errors["status"] = (
            f"Status must be one of: {', '.join(VALID_STATUSES)}."
        )

    if errors:
        raise ValidationError(errors)

    return {
        "title": title,
        "owner": owner,
        "due_date": parsed_due_date,
        "priority": priority,
        "status": status,
    }


def validate_status(raw_status: str | None) -> str:
    """Validate a single status value for quick status updates."""
    status = (raw_status or "").strip()
    if status not in VALID_STATUSES:
        raise ValidationError(
            {"status": f"Invalid status '{status}'. Allowed values: {', '.join(VALID_STATUSES)}."}
        )
    return status


def validate_filters(raw_filters: dict[str, str | None]) -> tuple[dict[str, Any], list[str]]:
    """Sanitize query-string filter parameters and collect non-fatal warnings."""
    warnings: list[str] = []

    q = (raw_filters.get("q") or "").strip()
    owner = (raw_filters.get("owner") or "").strip()
    status = (raw_filters.get("status") or "").strip()
    priority = (raw_filters.get("priority") or "").strip()
    due_date_raw = (raw_filters.get("due_date") or "").strip()
    overdue_only = (raw_filters.get("overdue") or "").strip().lower() in ("1", "true", "yes", "on")

    if status and status not in VALID_STATUSES:
        warnings.append(f"Ignored invalid status filter '{status}'.")
        status = ""

    if priority and priority not in VALID_PRIORITIES:
        warnings.append(f"Ignored invalid priority filter '{priority}'.")
        priority = ""

    parsed_due_date = None
    if due_date_raw:
        parsed_due_date = parse_iso_date(due_date_raw)
        if parsed_due_date is None:
            warnings.append(
                f"Ignored invalid due date filter '{due_date_raw}'. Expected YYYY-MM-DD."
            )
            due_date_raw = ""

    cleaned = {
        "q": q,
        "owner": owner,
        "status": status,
        "priority": priority,
        "due_date": due_date_raw,
        "due_date_obj": parsed_due_date,
        "overdue": overdue_only,
    }
    return cleaned, warnings


def enrich_task(row: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Attach computed overdue and due-today flags to a task record."""
    ref_day = today or date.today()
    due = row["due_date"]
    if isinstance(due, str):
        due = parse_iso_date(due) or ref_day

    is_done = row["status"] == "Done"
    is_overdue = (due < ref_day) and not is_done
    is_due_today = (due == ref_day) and not is_done
    days_overdue = (ref_day - due).days if is_overdue else 0

    task = dict(row)
    task["due_date"] = due
    task["due_date_iso"] = due.isoformat()
    task["is_overdue"] = is_overdue
    task["is_due_today"] = is_due_today
    task["days_overdue"] = days_overdue
    return task


def list_tasks(filters: dict[str, Any] | None = None, today: date | None = None) -> list[dict[str, Any]]:
    """Fetch tasks matching optional multi-filter criteria."""
    ref_day = today or date.today()
    filters = filters or {}

    clauses: list[str] = []
    params: list[Any] = []

    if filters.get("q"):
        clauses.append("title ILIKE %s")
        params.append(f"%{filters['q']}%")

    if filters.get("owner"):
        clauses.append("owner ILIKE %s")
        params.append(f"%{filters['owner']}%")

    if filters.get("status"):
        clauses.append("status = %s")
        params.append(filters["status"])

    if filters.get("priority"):
        clauses.append("priority = %s")
        params.append(filters["priority"])

    if filters.get("due_date_obj"):
        clauses.append("due_date = %s")
        params.append(filters["due_date_obj"])

    if filters.get("overdue"):
        clauses.append("due_date < %s AND status <> 'Done'")
        params.append(ref_day)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT id, title, owner, due_date, priority, status
        FROM tasks
        {where_sql}
        ORDER BY
            CASE WHEN due_date < %s AND status <> 'Done' THEN 0 ELSE 1 END,
            due_date ASC,
            CASE priority
                WHEN 'High' THEN 1
                WHEN 'Medium' THEN 2
                ELSE 3
            END,
            id DESC;
    """
    params.append(ref_day)

    with get_db_cursor() as cur:
        cur.execute(query, params)
        rows = cur.fetchall()
    return [enrich_task(row, today=ref_day) for row in rows]


def get_task(task_id: int, today: date | None = None) -> dict[str, Any] | None:
    """Return a single task by primary key or None if it does not exist."""
    with get_db_cursor() as cur:
        cur.execute(
            "SELECT id, title, owner, due_date, priority, status FROM tasks WHERE id = %s;",
            (task_id,),
        )
        row = cur.fetchone()
    return enrich_task(row, today=today) if row else None


def create_task(data: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Validate and insert a new task, returning the created record."""
    cleaned = validate_task_payload(data)
    with get_db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO tasks (title, owner, due_date, priority, status)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, title, owner, due_date, priority, status;
            """,
            (
                cleaned["title"],
                cleaned["owner"],
                cleaned["due_date"],
                cleaned["priority"],
                cleaned["status"],
            ),
        )
        row = cur.fetchone()
    return enrich_task(row, today=today)


def update_task(task_id: int, data: dict[str, Any], today: date | None = None) -> dict[str, Any] | None:
    """Validate and update an existing task by ID. Returns None if not found."""
    cleaned = validate_task_payload(data)
    with get_db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE tasks
            SET title = %s, owner = %s, due_date = %s, priority = %s, status = %s
            WHERE id = %s
            RETURNING id, title, owner, due_date, priority, status;
            """,
            (
                cleaned["title"],
                cleaned["owner"],
                cleaned["due_date"],
                cleaned["priority"],
                cleaned["status"],
                task_id,
            ),
        )
        row = cur.fetchone()
    return enrich_task(row, today=today) if row else None


def update_task_status(task_id: int, raw_status: str | None, today: date | None = None) -> dict[str, Any] | None:
    """Validate and update only the status of a task. Returns None if not found."""
    status = validate_status(raw_status)
    with get_db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE tasks
            SET status = %s
            WHERE id = %s
            RETURNING id, title, owner, due_date, priority, status;
            """,
            (status, task_id),
        )
        row = cur.fetchone()
    return enrich_task(row, today=today) if row else None


def delete_task(task_id: int) -> dict[str, Any] | None:
    """Delete a task by ID and return the deleted row, or None if not found."""
    with get_db_cursor(commit=True) as cur:
        cur.execute(
            "DELETE FROM tasks WHERE id = %s RETURNING id, title, owner, due_date, priority, status;",
            (task_id,),
        )
        row = cur.fetchone()
    return dict(row) if row else None


def get_summary_counts(today: date | None = None) -> dict[str, int]:
    """Return live aggregate counts for To Do, In Progress, Done, Overdue, and Total."""
    ref_day = today or date.today()
    with get_db_cursor() as cur:
        cur.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE status = 'To Do') AS todo,
                COUNT(*) FILTER (WHERE status = 'In Progress') AS in_progress,
                COUNT(*) FILTER (WHERE status = 'Done') AS done,
                COUNT(*) FILTER (WHERE due_date < %s AND status <> 'Done') AS overdue
            FROM tasks;
            """,
            (ref_day,),
        )
        row = cur.fetchone()
    return {
        "total": int(row["total"]),
        "todo": int(row["todo"]),
        "in_progress": int(row["in_progress"]),
        "done": int(row["done"]),
        "overdue": int(row["overdue"]),
    }


def list_owners() -> list[str]:
    """Return sorted distinct owner names for filter suggestions."""
    with get_db_cursor() as cur:
        cur.execute("SELECT DISTINCT owner FROM tasks ORDER BY owner ASC;")
        rows = cur.fetchall()
    return [row["owner"] for row in rows]


def build_sample_tasks(today: date | None = None) -> list[dict[str, Any]]:
    """Build 5 fictional university-project sample tasks relative to today."""
    ref_day = today or date.today()
    return [
        {
            "title": "Design PostgreSQL schema and init script",
            "owner": "Omar",
            "due_date": ref_day - timedelta(days=3),
            "priority": "High",
            "status": "Done",
        },
        {
            "title": "Write multi-stage Dockerfile for Flask service",
            "owner": "Mona",
            "due_date": ref_day - timedelta(days=2),
            "priority": "High",
            "status": "In Progress",
        },
        {
            "title": "Build responsive task board and filter bar UI",
            "owner": "Sara",
            "due_date": ref_day + timedelta(days=1),
            "priority": "Medium",
            "status": "In Progress",
        },
        {
            "title": "Verify Docker named volume persistence test",
            "owner": "Ali",
            "due_date": ref_day + timedelta(days=3),
            "priority": "High",
            "status": "To Do",
        },
        {
            "title": "Draft architecture diagram and scaling notes in README",
            "owner": "Nour",
            "due_date": ref_day + timedelta(days=5),
            "priority": "Low",
            "status": "To Do",
        },
    ]


def seed_sample_tasks_if_empty(today: date | None = None) -> int:
    """Insert 5 fictional sample tasks ONLY when the tasks table has zero rows."""
    samples = build_sample_tasks(today=today)
    with get_db_cursor(commit=True) as cur:
        # Advisory lock prevents duplicate seeding when multiple Gunicorn workers boot.
        cur.execute("SELECT pg_advisory_xact_lock(424205);")
        cur.execute("SELECT COUNT(*) AS total FROM tasks;")
        if int(cur.fetchone()["total"]) > 0:
            return 0
        for item in samples:
            cur.execute(
                """
                INSERT INTO tasks (title, owner, due_date, priority, status)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (
                    item["title"],
                    item["owner"],
                    item["due_date"],
                    item["priority"],
                    item["status"],
                ),
            )
    return len(samples)

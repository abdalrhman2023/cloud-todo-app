"""Flask routes, request handling, and server-side rendering for Cloud To-Do."""

from __future__ import annotations

from datetime import date, datetime, timezone
import os
import platform
import socket
from typing import Any
from urllib.parse import urlencode

from dotenv import load_dotenv
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
import psycopg2

from db import check_db_health, init_db
from tasks import (
    VALID_PRIORITIES,
    VALID_STATUSES,
    ValidationError,
    create_task,
    delete_task,
    get_summary_counts,
    get_task,
    list_owners,
    list_tasks,
    seed_sample_tasks_if_empty,
    update_task,
    update_task_status,
    validate_filters,
)

load_dotenv()


def create_app(*, initialize_database: bool = True) -> Flask:
    """Application factory so tests and Gunicorn share the same configuration."""
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-change-me-in-env")

    if initialize_database:
        _bootstrap_database(app)

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "valid_priorities": VALID_PRIORITIES,
            "valid_statuses": VALID_STATUSES,
            "today_iso": date.today().isoformat(),
        }

    def _safe_next_url(default_endpoint: str = "index") -> str:
        """Return a safe relative redirect target to keep active filters/view."""
        next_url = (request.form.get("next") or request.args.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return next_url
        return url_for(default_endpoint)

    def _render_dashboard(
        *,
        form_values: dict[str, str] | None = None,
        form_errors: dict[str, str] | None = None,
        action_error: str | None = None,
        status_code: int = 200,
    ):
        filters, filter_warnings = validate_filters(
            {
                "q": request.args.get("q"),
                "owner": request.args.get("owner"),
                "status": request.args.get("status"),
                "priority": request.args.get("priority"),
                "due_date": request.args.get("due_date"),
                "overdue": request.args.get("overdue"),
            }
        )
        view_mode = (request.args.get("view") or "table").strip().lower()
        if view_mode not in ("table", "board"):
            view_mode = "table"

        tasks_list = list_tasks(filters)
        summary = get_summary_counts()
        owners = list_owners()

        grouped_tasks = {
            status_name: [t for t in tasks_list if t["status"] == status_name]
            for status_name in VALID_STATUSES
        }

        has_active_filters = any(
            [
                filters["q"],
                filters["owner"],
                filters["status"],
                filters["priority"],
                filters["due_date"],
                filters["overdue"],
            ]
        )

        # Build query string without view so view toggle preserves filters.
        preserved_params = {
            k: v
            for k, v in {
                "q": filters["q"],
                "owner": filters["owner"],
                "status": filters["status"],
                "priority": filters["priority"],
                "due_date": filters["due_date"],
                "overdue": "1" if filters["overdue"] else "",
            }.items()
            if v
        }
        table_view_url = url_for("index") + (
            "?" + urlencode({**preserved_params, "view": "table"})
        )
        board_view_url = url_for("index") + (
            "?" + urlencode({**preserved_params, "view": "board"})
        )

        default_form = {
            "title": "",
            "owner": "",
            "due_date": date.today().isoformat(),
            "priority": "Medium",
            "status": "To Do",
        }
        if form_values:
            default_form.update(form_values)

        return (
            render_template(
                "index.html",
                tasks=tasks_list,
                grouped_tasks=grouped_tasks,
                summary=summary,
                owners=owners,
                filters=filters,
                filter_warnings=filter_warnings,
                has_active_filters=has_active_filters,
                view_mode=view_mode,
                table_view_url=table_view_url,
                board_view_url=board_view_url,
                form_values=default_form,
                form_errors=form_errors or {},
                action_error=action_error,
                current_url=request.full_path.rstrip("?"),
            ),
            status_code,
        )

    @app.route("/", methods=["GET"])
    def index():
        return _render_dashboard()

    @app.route("/tasks", methods=["POST"])
    def create_task_route():
        submitted = {
            "title": request.form.get("title", ""),
            "owner": request.form.get("owner", ""),
            "due_date": request.form.get("due_date", ""),
            "priority": request.form.get("priority", ""),
            "status": request.form.get("status", "To Do"),
        }
        try:
            created = create_task(submitted)
        except ValidationError as exc:
            return _render_dashboard(
                form_values=submitted,
                form_errors=exc.errors,
                status_code=400,
            )

        flash(f'Task "{created["title"]}" assigned to {created["owner"]} was created.', "success")
        return redirect(_safe_next_url())

    @app.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    def edit_task_route(task_id: int):
        existing = get_task(task_id)
        if existing is None:
            return (
                render_template(
                    "error.html",
                    code=404,
                    title="Task Not Found",
                    message=f"Task #{task_id} does not exist or was already deleted.",
                ),
                404,
            )

        if request.method == "GET":
            form_values = {
                "title": existing["title"],
                "owner": existing["owner"],
                "due_date": existing["due_date_iso"],
                "priority": existing["priority"],
                "status": existing["status"],
            }
            return render_template(
                "edit.html",
                task=existing,
                owners=list_owners(),
                form_values=form_values,
                form_errors={},
                next_url=request.args.get("next", url_for("index")),
            )

        submitted = {
            "title": request.form.get("title", ""),
            "owner": request.form.get("owner", ""),
            "due_date": request.form.get("due_date", ""),
            "priority": request.form.get("priority", ""),
            "status": request.form.get("status", ""),
        }
        try:
            updated = update_task(task_id, submitted)
        except ValidationError as exc:
            return (
                render_template(
                    "edit.html",
                    task=existing,
                    owners=list_owners(),
                    form_values=submitted,
                    form_errors=exc.errors,
                    next_url=_safe_next_url(),
                ),
                400,
            )

        if updated is None:
            flash(f"Task #{task_id} no longer exists.", "error")
            return redirect(url_for("index"))

        flash(f'Task "{updated["title"]}" was updated.', "success")
        return redirect(_safe_next_url())

    @app.route("/tasks/<int:task_id>/status", methods=["POST"])
    def update_status_route(task_id: int):
        new_status = request.form.get("status", "")
        try:
            updated = update_task_status(task_id, new_status)
        except ValidationError as exc:
            return _render_dashboard(
                action_error=str(exc),
                status_code=400,
            )

        if updated is None:
            return (
                render_template(
                    "error.html",
                    code=404,
                    title="Task Not Found",
                    message=f"Task #{task_id} does not exist or was already deleted.",
                ),
                404,
            )

        flash(f'Moved "{updated["title"]}" to {updated["status"]}.', "success")
        return redirect(_safe_next_url())

    @app.route("/tasks/<int:task_id>/delete", methods=["POST"])
    def delete_task_route(task_id: int):
        deleted = delete_task(task_id)
        if deleted is None:
            flash(f"Task #{task_id} was not found.", "error")
            return redirect(_safe_next_url())

        flash(f'Deleted task "{deleted["title"]}".', "info")
        return redirect(_safe_next_url())

    @app.route("/tasks/seed", methods=["POST"])
    def seed_tasks_route():
        inserted = seed_sample_tasks_if_empty()
        if inserted > 0:
            flash(f"Loaded {inserted} fictional sample tasks.", "success")
        else:
            flash("Sample tasks are only loaded when the task list is empty.", "info")
        return redirect(url_for("index"))

    @app.route("/health", methods=["GET"])
    def health():
        db_status = check_db_health()
        overall_ok = db_status["connected"]
        payload = {
            "status": "ok" if overall_ok else "degraded",
            "service": "cloud-todo-web",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "container": {
                "hostname": socket.gethostname(),
                "python_version": platform.python_version(),
            },
            "database": db_status,
        }
        http_code = 200 if overall_ok else 503

        wants_json = (
            request.args.get("format", "").strip().lower() == "json"
            or (
                request.accept_mimetypes.best_match(["application/json", "text/html"])
                == "application/json"
                and request.accept_mimetypes["application/json"]
                > request.accept_mimetypes["text/html"]
            )
        )
        if wants_json:
            return jsonify(payload), http_code

        return render_template("health.html", health=payload), http_code

    @app.errorhandler(psycopg2.Error)
    def handle_database_error(exc: psycopg2.Error):
        app.logger.exception("Database error encountered: %s", exc)
        return (
            render_template(
                "error.html",
                code=503,
                title="Database Service Unavailable",
                message=(
                    "The web application could not communicate with the PostgreSQL container. "
                    "Verify that the database container is running and healthy."
                ),
            ),
            503,
        )

    @app.errorhandler(404)
    def handle_not_found(_exc):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page or task you requested does not exist.",
            ),
            404,
        )

    @app.errorhandler(405)
    def handle_method_not_allowed(_exc):
        return (
            render_template(
                "error.html",
                code=405,
                title="Method Not Allowed",
                message="This action requires a form submission (POST request).",
            ),
            405,
        )

    return app


def _bootstrap_database(app: Flask) -> None:
    """Initialize schema and optionally seed sample tasks on first startup."""
    try:
        init_db()
        auto_seed = os.environ.get("AUTO_SEED", "true").strip().lower() in ("1", "true", "yes")
        if auto_seed:
            seed_sample_tasks_if_empty()
    except Exception as exc:
        # Allow the app to boot so /health can clearly report degraded DB status.
        app.logger.warning("Database bootstrap deferred or failed: %s", exc)


app = create_app(initialize_database=os.environ.get("SKIP_DB_INIT", "").lower() != "true")

if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)

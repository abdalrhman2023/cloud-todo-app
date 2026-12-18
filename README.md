# Project 04: Dockerized Cloud To-Do Web Application

A multi-container task manager built for a university **Cloud Computing** course using **Python 3 + Flask** (server-rendered Jinja2 templates) and **PostgreSQL 16**, orchestrated with **Docker Compose** and backed by a named Docker volume (`pgdata`) for persistent storage.

---

## Architecture

The system runs as **two isolated containers** on a custom Docker bridge network (`todo_net`). The browser communicates only with the `web` container over the exposed host port (`5000`); the `db` container is never exposed publicly and is reached internally via Docker DNS (`db:5432`).

### Mermaid Diagram

```mermaid
flowchart LR
    Browser["Student Browser<br/>(HTTP :5000)"] --> Web["web Container<br/>Flask + Gunicorn<br/>(python:3.12-slim)"]
    Web -- "todo_net bridge<br/>SQL over TCP :5432" --> DB["db Container<br/>PostgreSQL 16<br/>(postgres:16-alpine)"]
    DB --> Vol[("Named Volume<br/>pgdata<br/>/var/lib/postgresql/data")]
```

### ASCII Diagram

```text
+-------------------+        HTTP :5000        +-----------------------------------+
|                   | -----------------------> |  web container (cloud-todo-web)   |
|  Student Browser  |                          |  Python 3.12 + Flask + Gunicorn   |
|                   | <----------------------- |  app.py -> tasks.py -> db.py      |
+-------------------+      HTML / JSON         +-----------------+-----------------+
                                                                 |
                                                  Docker bridge network (todo_net)
                                                     PostgreSQL TCP db:5432
                                                                 |
                                                                 v
                                               +-----------------+-----------------+
                                               |  db container (cloud-todo-db)     |
                                               |  PostgreSQL 16 (alpine)           |
                                               |  healthcheck: pg_isready          |
                                               +-----------------+-----------------+
                                                                 |
                                                           volume mount
                                                                 |
                                                                 v
                                               +-----------------------------------+
                                               |  Docker Named Volume: pgdata      |
                                               |  /var/lib/postgresql/data         |
                                               +-----------------------------------+
```

---

## Project Structure

| File / Directory | Purpose |
| --- | --- |
| `app.py` | Flask application factory, HTTP routes, request/response handling, `/health`, and error handlers. |
| `tasks.py` | Strict server-side validation, overdue calculations, status summaries, and PostgreSQL CRUD/filter queries. |
| `db.py` | Environment-driven PostgreSQL connection helper, schema auto-initialization (`CREATE TABLE IF NOT EXISTS tasks`), and `SELECT 1` health probe. |
| `templates/` | Jinja2 HTML templates (`base.html`, `index.html`, `edit.html`, `health.html`, `error.html`). |
| `static/` | Responsive stylesheet (`style.css`) and lightweight progressive-enhancement script (`app.js`). |
| `Dockerfile` | Lightweight `python:3.12-slim` image with layer-cached dependency install, non-root user, healthcheck, and Gunicorn. |
| `docker-compose.yml` | Two-container orchestration (`web` + `db`), custom bridge network (`todo_net`), named volume (`pgdata`), and `depends_on: condition: service_healthy`. |
| `requirements.txt` | Pinned Python dependencies (`Flask`, `gunicorn`, `psycopg2-binary`, `python-dotenv`). |
| `.env.example` | Placeholder environment variable template (copy to `.env`; `.env` is excluded via `.gitignore`). |

---

## Database Schema (`tasks`)

Automatically initialized on first startup via `db.py`:

| Column | Type | Constraints |
| --- | --- | --- |
| `id` | `SERIAL` | `PRIMARY KEY` |
| `title` | `VARCHAR(200)` | `NOT NULL`, non-blank |
| `owner` | `VARCHAR(100)` | `NOT NULL`, non-blank |
| `due_date` | `DATE` | `NOT NULL` (`YYYY-MM-DD`) |
| `priority` | `VARCHAR(10)` | `Low`, `Medium`, or `High` |
| `status` | `VARCHAR(20)` | `To Do`, `In Progress`, or `Done` |

---

## Features

1. **Full Task CRUD**: Create, view, edit, and delete tasks with title, owner, due date, priority, and status.
2. **Table & Board Views**: Switch seamlessly between a responsive Table view and a 3-column Kanban Board view.
3. **Quick Status Switching**: One-click `To Do` / `In Progress` / `Done` buttons on every task (using safe `POST` requests).
4. **Search & Multi-Filter**: Combine filters by title keyword (`q`), `owner`, `status`, `priority`, `due_date`, and `overdue` flag.
5. **Overdue Highlighting**: Automatically flags any task where `due_date < today` and `status != 'Done'` with a visual badge, day count, and row highlight.
6. **Live Summary Cards**: Top KPI cards showing live totals for `To Do`, `In Progress`, `Done`, and `Overdue`.
7. **Strict Server-Side Validation**: Rejects empty titles, empty owners, invalid dates, and invalid priority/status values with HTTP `400` and clear field-level messages (never HTTP `500`).
8. **Health Check (`/health`)**: Returns service & container metadata plus a live PostgreSQL `SELECT 1` probe in HTML or JSON (`GET /health?format=json` or `Accept: application/json`).
9. **First-Run Seeding**: Automatically inserts 5 fictional sample tasks only when the `tasks` table is empty on startup (plus an optional **Load Sample Tasks** button when empty).

---

## Setup & Run Instructions

### Prerequisites
- **Docker** and **Docker Compose** (v2+)

### 1. Configure Environment Variables

Copy the example file to `.env` and customize values if desired:

```bash
cp .env.example .env
```

*(On Windows PowerShell: `Copy-Item .env.example .env`)*

### 2. Build and Start the Containers

```bash
docker compose up --build
```

Or run in detached (background) mode:

```bash
docker compose up --build -d
```

Open the application in your browser:
- **Dashboard**: `http://localhost:5000`
- **Health Check (HTML)**: `http://localhost:5000/health`
- **Health Check (JSON)**: `http://localhost:5000/health?format=json`

### 3. Useful Lifecycle Commands

| Action | Command |
| --- | --- |
| Start (build if needed) | `docker compose up --build -d` |
| Check container health & status | `docker compose ps` |
| Tail live logs | `docker compose logs -f` |
| Stop & remove containers (**keeps data**) | `docker compose down` |
| Full reset (**deletes `pgdata` volume**) | `docker compose down -v` |

---

## Verification & Persistence Test Steps

### 1. Verify Health Endpoint

```bash
curl -i "http://localhost:5000/health?format=json"
```

Expected: HTTP `200 OK` with `"status": "ok"` and `"connected": true`.

### 2. Verify Validation (Reject Invalid Input)

```bash
# Reject empty title and invalid date (expected HTTP 400)
curl -i -X POST http://localhost:5000/tasks \
  -d "title=&owner=Mona&due_date=2026-02-30&priority=High&status=To Do"
```

### 3. Verify Data Persistence Across Container Removal & Recreation

1. Add a unique task through the UI or via `curl`:
   ```bash
   curl -i -X POST http://localhost:5000/tasks \
     -d "title=Persistence Check Task&owner=Omar&due_date=2026-12-30&priority=High&status=To Do"
   ```
2. Stop and **remove** both containers **without** `-v` (preserves the `pgdata` named volume):
   ```bash
   docker compose down
   ```
3. Recreate and start fresh containers:
   ```bash
   docker compose up -d
   ```
4. Reload `http://localhost:5000` (or inspect via `curl http://localhost:5000`) and confirm **"Persistence Check Task"** is still present in PostgreSQL.

### 4. Verify Graceful Handling of a Stopped Database

```bash
docker compose stop db
curl -i "http://localhost:5000/health?format=json"   # Returns HTTP 503 ("degraded")
docker compose start db
```

---

## Scope & Limitations

- **No Authentication / Accounts**: By design for this course scope, owners are simple text names rather than authenticated user accounts.
- **No Real-Time Collaboration**: Page updates occur on standard HTTP request/response cycles (no WebSockets or push notifications).
- **Single-Host Local Deployment**: Docker Compose manages one host machine; there is no built-in multi-node orchestration or automatic failover.
- **No Automated Backups**: Data persists in the local Docker named volume `pgdata`, but production deployments require scheduled off-host database backups.

---

## How the System Would Scale for More Users and Data

If this prototype grew from a small student group to thousands of users and millions of tasks:

1. **Stateless Web Tier & Horizontal Scaling**:
   - Because `web` stores zero state on disk (all state lives in PostgreSQL), multiple Flask/Gunicorn replicas can run behind a **Load Balancer** (e.g., Nginx, HAProxy, or a cloud ALB) with HTTPS/TLS termination.
   - Move Flask flash/session state or rate-limiting counters to a shared in-memory store like **Redis** if sessions expand.
2. **Managed Database & Connection Pooling**:
   - Replace the single `db` container with a **Managed PostgreSQL** service (e.g., Cloud SQL, Amazon RDS, or Neon) featuring Multi-AZ failover and automated point-in-time backups.
   - Add a connection pooler (**PgBouncer**) so hundreds of web workers multiplex onto a bounded pool of PostgreSQL connections.
3. **Query & Storage Scaling**:
   - Add pagination (`LIMIT`/`OFFSET` or keyset cursor pagination) to `list_tasks` so large task lists never render thousands of rows at once.
   - Add composite and trigram (`pg_trgm`) indexes for fast `ILIKE` title/owner search, and route heavy read/dashboard queries to **PostgreSQL Read Replicas**.
4. **Orchestration, Security & Observability**:
   - Introduce proper user authentication (OAuth2 / OIDC), role-based access control, CSRF protection, centralized structured logging, Prometheus/OpenTelemetry metrics, and container orchestration (ECS, Cloud Run, or Kubernetes) with autoscaling driven by CPU/request latency.

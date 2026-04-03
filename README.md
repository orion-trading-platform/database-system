# Trading Platform API

Backend for a trading platform: **Go** in `api-go/` is intended for **deployment** against GCP Bigtable. **FastAPI** in `api/` drives **local development**, **pytest**, Scalar docs, and an **in-memory Bigtable mock** so you can work without GCP.

**Architecture overview:** [api/docs/architecture.md](api/docs/architecture.md)

## For Other Teams: Using This API

### Quick Start (Local Development)

Local mode uses an in-memory Bigtable mock. It is **not** the process default in code: set `USE_LOCAL_DB=true` in the environment. Copy the example env file before running anything.

```bash
cd api

# Local mode and other settings (see .env.example)
cp .env.example .env

# Install dependencies (add --all-extras if you will run tests)
uv sync

# Optional: seed with explicit counts. On first startup the app also auto-seeds
# the in-memory Bigtable when local mode is on and storage is empty.
# After seeding, the console prints startDate/endDate pairs for /api/ledger/summary
# (current UTC month and last 7 days). Use --as-of YYYY-MM-DD to fix the anchor day.
uv run python seed.py

# Start the server
uv run uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs for interactive API documentation.

### Quick Start (Docker)

From the `api/` directory, Compose builds and runs the service. **`docker-compose.yml` sets `USE_LOCAL_DB=false`**, so the container expects reachable GCP Bigtable credentials in `.env`, not the local mock.

```bash
cd api
docker compose up -d --build
```

The API will be available at http://localhost:8000/docs.

---

## For Contributors: Development Setup

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) package manager

Dev tools such as [ruff](https://docs.astral.sh/ruff/) and pytest are installed via optional dependencies; use `uv run` so the project virtual environment is used.

### Setup

```bash
git clone <repo-url>
cd 413-database-system/api

uv sync --all-extras
cp .env.example .env
```

### Development Workflow

```bash
uv run uvicorn main:app --reload --port 8000

uv run ruff format .
uv run ruff check .

uv run pytest
```

### Go API (`api-go/`)

```bash
cd api-go
go test ./...
go run .
```

Adjust port and config in `api-go` as needed for your environment.

# Trading Platform API

A trading platform API built with FastAPI, Cloud SQL (PostgreSQL), and Bigtable. This repository also includes a Go implementation under `api-go/`.

## For Other Teams: Using This API

### Quick Start (Local Development)

Local mode uses SQLite for relational data and an in-memory Bigtable mock. It is **not** the process default in code: you need `USE_LOCAL_DB=true` in the environment. The simplest way is to copy the example env file before running anything.

```bash
cd api

# Local mode and other settings (see .env.example)
cp .env.example .env

# Install dependencies (add --all-extras if you will run tests)
uv sync

# Optional: seed with explicit counts. On first startup the app also auto-seeds
# the in-memory Bigtable when local mode is on and storage is empty.
uv run python seed.py

# Start the server
uv run uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs for interactive API documentation.

### Quick Start (Docker)

From the `api/` directory, Compose builds and runs the service. **`docker-compose.yml` sets `USE_LOCAL_DB=false`**, so the container expects reachable Cloud SQL and Bigtable configuration in `.env`, not the local mock.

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

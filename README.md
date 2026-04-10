# Trading Platform API

Backend for a trading platform: **Go** in `api-go/` is intended for **deployment** against GCP Bigtable. **FastAPI** in `api/` drives **local development**, **pytest**, Scalar docs, and an **in-memory Bigtable mock** so you can work without GCP.

**Architecture overview:** [docs/architecture.md](docs/architecture.md)

## For Other Teams: Using This API

### Quick Start (Local Development)

By default the Python app runs against the in-memory mock (equivalent to **`USE_LOCAL_DB=true`** when the variable is unset). Copy **`.env.example`** to **`.env`** if you want to override settings or use real Bigtable.

```bash
cd api

cp .env.example .env   # optional unless you change defaults or use GCP

# IMPORTANT: You must generate secure JWT secrets for the API to start.
# Run these commands and paste the output into your .env file:
# python3 -c "import secrets; print(f'ACCESS_SECRET_KEY={secrets.token_hex(32)}')"
# python3 -c "import secrets; print(f'REFRESH_SECRET_KEY={secrets.token_hex(32)}')"

uv sync

# Optional: seed with explicit counts. On first startup the app also auto-seeds
# when storage is empty and the in-memory backend is active.
# After seeding, the console prints startDate/endDate pairs for /api/ledger/summary
# (current UTC month and last 7 days). Use --as-of YYYY-MM-DD to fix the anchor day.
uv run python seed.py

uv run uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs for interactive API documentation.

For **real GCP Bigtable**, set **`USE_LOCAL_DB=false`** and provide **`BIGTABLE_PROJECT_ID`** and **`BIGTABLE_INSTANCE_ID`** in **`.env`**. **`pytest`** always uses the in-memory backend regardless of **`.env`**.

### Quick Start (Docker)

From the **`api/`** directory, Compose builds and runs the service. **`docker-compose.yml` sets `USE_LOCAL_DB=false`**, so the container expects reachable GCP Bigtable credentials in **`.env`**, not the local mock.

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

Use **`uv run`** so the project virtual environment is used. **`uv sync`** installs runtime + default **dev** group (pytest, ruff, httpx).

### Setup

```bash
git clone <repo-url>
cd 413-database-system/api
uv sync
cp .env.example .env   # optional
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

### Email Templates

Transactional email HTML lives in two places:

| Path | Used by |
|---|---|
| `api/emails/` | Python — loaded at runtime via `pathlib` |
| `api-go/handlers/emails/` | Go — embedded into the binary at compile time via `//go:embed` |

Both directories hold identical files. Templates are authored in the frontend repo at `comp413frontend/packages/transactional/emails/` using react-email, then exported to HTML and committed here.

To update a template:
1. Edit the `.tsx` file in `comp413frontend/packages/transactional/emails/`
2. Run `npm run export` from `packages/transactional/`
3. Copy the output from `out/` into **both** directories above
4. Commit the updated `.html` files in this repo

Dynamic values (e.g. reset token, expiry time) are injected as `{{placeholder}}` strings — the backends substitute them before calling Resend.

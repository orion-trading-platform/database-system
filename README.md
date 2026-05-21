# Orion Database, Auth, and Ledger API

System-of-record service for the Orion paper-trading platform. This repository owns authentication, user accounts, balances, holdings, order persistence, market snapshots, transactions, and ledger/accounting views.

There are two implementation paths:

- **`api/` — Python FastAPI:** local development, pytest, Scalar/OpenAPI docs, and an in-memory Bigtable-compatible store so the platform can run without GCP.
- **`api-go/` — Go + Chi:** deployment-oriented API backed by Google Cloud Bigtable, with matching storage semantics and validation behavior where implemented.

Architecture details are documented in [`docs/architecture.md`](docs/architecture.md).

## Responsibilities

- **Auth:** email/password auth, Google login support, JWT access/refresh tokens, refresh-token revocation, password reset, password change, account deletion, reCAPTCHA checks, Argon2id password hashing.
- **Accounts:** account creation, cash balance reads/updates, optimistic balance versioning, authenticated `GET /auth/me/accounts` flow.
- **Holdings:** current positions, active held-ticker discovery for market-data cache warming, and holding updates from order settlement.
- **Orders:** storage and status updates for pending, partially filled, filled, cancelled, and rejected orders.
- **Transactions and ledger:** unified ledger rows for trades, deposits, withdrawals, rejected/cancelled events, account summaries, activity lists, detail drawer lookups, and historical portfolio values.
- **Market data persistence:** ticker directory, cached stock snapshots, and historical market-data tick ingestion.
- **Operational parity:** Python local-dev routes and Go deployment routes share row-key conventions, ledger semantics, and test coverage where possible.

## Local development: Python API

The Python app defaults to the in-memory Bigtable mock when `USE_LOCAL_DB` is unset or `true`. This is the recommended path for local development.

```bash
git clone https://github.com/orion-trading-platform/database-system.git
cd database-system/api

uv sync
cp .env.example .env
```

Generate secure local JWT secrets and paste them into `.env`:

```bash
python3 -c "import secrets; print('ACCESS_SECRET_KEY=' + secrets.token_hex(32))"
python3 -c "import secrets; print('REFRESH_SECRET_KEY=' + secrets.token_hex(32))"
```

Run the API:

```bash
uv run uvicorn main:app --reload --port 8000
```

Open `http://localhost:8000/docs` for Scalar API documentation.

On first startup with the in-memory backend, the app auto-seeds demo users, tickers, ledger data, and coverage data if storage is empty. You can also seed manually:

```bash
uv run python seed.py
```

## Local development: Go API

```bash
cd database-system/api-go
cp .env.example .env
go test ./...
go run .
```

The Go API is intended for production-style Bigtable runs. Set `BIGTABLE_PROJECT_ID`, `BIGTABLE_INSTANCE_ID`, JWT secrets, service auth key, and optional Redis/email settings in `api-go/.env`.

## Environment variables

Common local settings in `api/.env`:

```bash
USE_LOCAL_DB=true
USE_REDIS=false
ACCESS_SECRET_KEY=replace-with-secure-random-value
REFRESH_SECRET_KEY=replace-with-secure-random-value
SERVICE_AUTH_KEY=internal-service-auth-key
RESET_PASSWORD_URL=http://localhost:5173/#/reset-password
RESEND_API_KEY=re_...
FROM_EMAIL=noreply@send.oriontrading.pro
# RECAPTCHA_SECRET_KEY=...
```

For real Bigtable:

```bash
USE_LOCAL_DB=false
BIGTABLE_PROJECT_ID=your-project-id
BIGTABLE_INSTANCE_ID=your-instance-id
```

`pytest` always uses the in-memory backend regardless of `.env`.

## API surface

| Area | Representative endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `POST /auth/login`, `POST /auth/login/google`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`, `GET /auth/me/accounts`, `POST /auth/forgot-password`, `POST /auth/reset-password`, `POST /auth/change-password`, `DELETE /auth/me` |
| Accounts | `GET /accounts/{account_id}/balance`, `PATCH /accounts/{account_id}/balance`, `POST /accounts/{u_id}`, `DELETE /accounts/{account_id}` |
| Holdings | `GET /holdings/{acc_id}`, `GET /holdings/{acc_id}/{ticker}`, `PUT /holdings/{acc_id}`, `GET /holdings/_active_tickers` |
| Orders | `POST /orders`, `GET /orders/active`, `GET /orders/{ticker}/{timestamp}`, `PATCH /orders/{ticker}/{timestamp}/status`, `DELETE /orders/{ticker}/{timestamp}` |
| Tickers/watchlists | `GET /tickers`, `POST /tickers/bulk`, `GET /watchlists/{u_id}`, `POST /watchlists/{u_id}`, `DELETE /watchlists/{u_id}/{ticker}` |
| Market snapshots | `GET /snapshots`, `PUT /snapshots`, `PUT /snapshots/bulk`, `POST /market-data/ticks`, `GET /market-data/history` |
| Transactions/ledger | `POST /transactions`, `GET /transactions`, `GET /api/ledger/summary`, `GET /api/ledger/activity`, `GET /api/ledger/activity/{id}`, `GET /api/ledger/history` |

Routes that are called by internal services can use `X-Service-Key: <SERVICE_AUTH_KEY>` where supported. User-facing routes generally require a bearer access token.

## Tests and checks

```bash
# Python API
cd database-system/api
uv run ruff format .
uv run ruff check .
uv run pytest

# Go API
cd ../api-go
go test ./...
```

The repository also includes JMeter and verification scripts under `jmeter/` and `scripts/` for ledger/API consistency checks.

## Docker

From `api/`, Compose builds and runs the Python service. The current `docker-compose.yml` is configured for a real Bigtable-style container run, so ensure credentials and `.env` are set before using it.

```bash
cd database-system/api
docker compose up -d --build
```

## Email templates

Transactional email HTML lives in both backend implementations:

| Path | Used by |
| --- | --- |
| `api/emails/` | Python API — loaded at runtime with `pathlib` |
| `api-go/handlers/emails/` | Go API — embedded into the binary at compile time with `//go:embed` |

Source templates are authored in the frontend repository at `frontend/packages/transactional/emails/` using React Email. To update a template:

1. Edit the `.tsx` template in `frontend/packages/transactional/emails/`.
2. Run `npm run export -w transactional` from the frontend repo root.
3. Copy the generated HTML from `frontend/packages/transactional/out/` into both directories listed above.
4. Commit the updated `.html` files in this repo.

Dynamic values such as reset tokens and expiry times are injected as `{{placeholder}}` strings by the backend before sending via Resend.

## Deployment notes

The Go service is the deployment-oriented path. The workflow under `.github/workflows/deploy-api-go.yml` builds and deploys the Go API to Cloud Run, using Bigtable for persistence and runtime secrets from GCP-managed configuration.

For public/demo deployments, review CORS, service-auth key handling, Redis token storage, Secret Manager setup, and domain-specific email settings before exposing the API outside the class environment.

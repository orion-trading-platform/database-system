# Database API Architecture

FastAPI (`api/`) for local dev, tests, and OpenAPI; Chi + **`api-go/`** for production against GCP Bigtable. The Python app uses an in-memory Bigtable-compatible store when **`USE_LOCAL_DB`** is true (the default in settings when unset); see **[README.md](../README.md)** for real Bigtable vs Docker.

## Stacks

| | |
| --- | --- |
| **Production** | `api-go/` → Bigtable (mock off). |
| **Local / CI** | `api/` → mock in **`database/bigtable.py`**; pytest; Scalar at **`/docs`**. |

**`seed.py`** loads demo data; sample transactions use `write_transaction_ledger_row` into **`Ledger`** only.

## Transactions and Ledger

The old dedicated Bigtable **`Transactions`** table is **removed**. Those events are stored only in **`Ledger`** (same as **`TABLE_LEDGER`** in code): activity rows **`L#…`**, index **`I#{transaction_id}`**, column **`source=transactions_api`** so they are distinct from other ledger lines. Row keys and column names are shared by **`api/routers/transactions.py`** and **`api/routers/ledger.py`** via **`ledger_shared.py`** (Python) and the **`ledger`** package (Go).

| | |
| --- | --- |
| **`POST` / `GET` `/transactions`** | HTTP façade only: same URLs, JSON, and status codes as before the migration; those events are stored only in **`Ledger`**, not in a separate **`Transactions`** table. **`GET /transactions`** returns rows where **`source=transactions_api`**. |
| **`/api/ledger/*`** | Same **`TABLE_LEDGER`**: summaries **`S#…`**, activity **`L#…`**, lookup **`I#…`**. Can list **all** activity, including rows created by **`POST /transactions`**. History endpoint maps daily snapshots (where **`startDate == endDate`**). |

**Backwards compatibility:** only storage moved; clients need no changes. Python and Go match validation (e.g. **422** for bad **`type`**, missing **`account_id`**, invalid **`limit`**). Schemas: **`api/models/schemas.py`**; checks in **`api/tests/test_bigtable_endpoints.py`** and **`api-go/handlers/handlers_test.go`**.

## Bigtable tables (reference)

**`TABLE_*`** names live in **`database/bigtable.py`**: Users, Accounts, Tickers, Watchlists, MarketData, Snapshots, Orders, Holdings, **`Ledger`** (**`S#`** summaries for ranges or **`startDate==endDate`** daily history, **`L#`** activity, **`I#`** indexes). There is no **`Transactions`** table—see [Transactions and Ledger](#transactions-and-ledger) above.

## API endpoints ↔ Bigtable

Handlers live under **`api/routers/`**. Order row keys use **`TICKER#STATUS#TIMESTAMP`** (see **`repositories/order_repository.py`**). Market ticks use **`TICKER#reverse_timestamp`**.

### Auth and accounts

Auth uses **Argon2id** (m=65536, t=3, p=4, salt=16 B, hash=32 B, PHC string format) — identical parameters in Python (`passlib`) and Go (`golang.org/x/crypto/argon2`), so hashes stored by either backend are interoperable. JWT access tokens (15 min) and refresh tokens (30 days) are HS256-signed with separate `ACCESS_SECRET_KEY` / `REFRESH_SECRET_KEY`. Refresh token revocation is backed by Redis (auto-falls-back to in-memory for local dev).

| Request | Reads | Writes |
| --- | --- | --- |
| `POST /auth/register` | `Users` **`user_email#{email}`** (uniqueness) | `Users` **`user#{user_id}`** (padded id) and **`user_email#{email}`** index → `user_id` |
| `POST /auth/login` | `Users` **`user_email#{email}`** → **`user#{id}`** (Argon2id verify) | — (Redis token store) |
| `POST /auth/login/google` | `Users` **`user_email#{email}`** | `Users` rows (auto-create if new) |
| `POST /auth/token` | same as login | — |
| `POST /auth/refresh` | Redis token store **`rt:{jti}`** | token store: old deleted, new written |
| `POST /auth/logout` | — | token store: **`rt:{jti}`** deleted |
| `GET /auth/me` | `Users` **`user#{id}`** | — |
| `GET /auth/me/accounts` | `Accounts` prefix **`account#`**, filter by `user_id` | — |
| `POST /auth/change-password` | `Users` **`user#{id}`** (Argon2id verify) | `Users` **`user#{id}`** (new hash) |
| `POST /auth/forgot-password` | `Users` **`user_email#{email}`** | token store: **`pr:{sha256(token)}`** → `user_id` (TTL 30 min) |
| `POST /auth/reset-password` | token store **`pr:{sha256(token)}`** | `Users` **`user#{id}`** (new hash); token store: delete |
| `GET /accounts/{account_id}/balance` | `Accounts` **`account#{account_id}`** | — |
| `PATCH /accounts/{account_id}/balance` | `Accounts` same row | `Accounts` same row (optimistic version) |

`account_id` on account routes is an **integer** in the API.

### Watchlists and tickers

| Request | Reads | Writes |
| --- | --- | --- |
| `GET /watchlists/{u_id}` | `Users` **`user#{u_id}`**; prefix **`watchlist#{u_id:020d}#`** on `Watchlists` | — |
| `POST /watchlists/{u_id}` | `Users`; **`ticker#{symbol}`** on `Tickers`; existing **`watchlist#{u_id:020d}#{ticker}`** | one `Watchlists` row **`watchlist#{u_id:020d}#{ticker}`** |
| `DELETE /watchlists/{u_id}/{ticker}` | **`watchlist#{u_id:020d}#{ticker}`** | delete that row |
| `GET /tickers` | prefix **`ticker#`** on `Tickers`, limit **10000**, filter/paginate in memory | — |
| `POST /tickers/bulk` | — | upsert many **`ticker#{symbol}`** (internal, **`X-Service-Key`** only; idempotent) so e.g. market data can register symbols before **`PUT /snapshots`** |

### Market data and snapshots

| Request | Reads | Writes |
| --- | --- | --- |
| `POST /market-data/ticks` | — | `MarketData` **`{ticker}#{rev_ts}`** |
| `GET /market-data/history` | prefix **`{ticker}#`** on `MarketData` | — |
| `GET /snapshots` | prefix **`snapshot#`** on `Snapshots`, limit **10000**, sort/page in memory | — |
| `PUT /snapshots` | **`ticker#{symbol}`** on `Tickers` (must exist) | **`snapshot#{symbol}`** on `Snapshots` |

### Orders and holdings

| Request | Reads | Writes |
| --- | --- | --- |
| `POST /orders` | — | `Orders` **`TICKER#PENDING#ts`** |
| `GET /orders/active` | prefix scans on `Orders` for **PENDING** / **PARTIALLY_FILLED** (per ticker), or table prefix scan + in-memory filter if no ticker | — |
| `GET /orders/{ticker}/{timestamp}` | up to two **`read_row`** attempts (**PENDING** then **PARTIALLY_FILLED**) | — |
| `DELETE /orders/{ticker}/{timestamp}` | up to two **`read_row`** attempts (**PENDING** then **PARTIALLY_FILLED**) | **`delete_row`** resolved key |
| `PATCH /orders/{ticker}/{timestamp}/status` | up to two **`read_row`** attempts (**PENDING** then **PARTIALLY_FILLED**) | **`delete_row`** old key, **`write_row`** new key (status may change key) |
| `GET /holdings/{acc_id}` | prefix **`{acc_id}#`** on `Holdings` | — |
| `PUT /holdings/{acc_id}` | — | **`{acc_id}#{ticker}`** upsert on `Holdings` |
| `GET /holdings/{acc_id}/{ticker}` | one **`{acc_id}#{ticker}`** row or zero-filled response | — |

### Transactions and ledger

| Request | Reads | Writes |
| --- | --- | --- |
| `POST /transactions` | — | `Ledger` activity **`L#…`** + index **`I#{transaction_id}`**, **`source=transactions_api`** |
| `GET /transactions?account_id=` | `Ledger` prefix **`L#salt#account#`**, rows with **`source=transactions_api`** only | — |
| `GET /api/ledger/summary` | `Ledger` **`S#…`** for account + date range | — |
| `GET /api/ledger/activity` | **`L#salt#account#`** scan up to **`MAX_ACTIVITY_SCAN_ROWS`**, filter + page in memory | — |
| `GET /api/ledger/activity/{id}` | **`I#{id}`** then follow to primary **`L#…`** | — |
| `GET /api/ledger/history` | **`S#salt#account#`** scan; filters for **`startDate == endDate`**; defaults to last 30 days; sorted chronologically | — |

How **`/transactions`** and **`/api/ledger`** relate to **`Ledger`** is covered in [Transactions and Ledger](#transactions-and-ledger) (section above).

## Workflow

Local setup, running the APIs, Docker, and tests are documented in the repository **[README.md](../README.md)**.

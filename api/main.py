"""Trading Platform API - Main Application."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from config import settings
from database import bigtable as bt
from database import cloudsql as sql
from database import redis as rs
from routers import (
    accounts,
    auth,
    holdings,
    ledger,
    market_data,
    orders,
    snapshots,
    tickers,
    transactions,
    users,
    watchlists,
)
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware  # <-- ADD THIS IMPORT
from services.limiter import limiter


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup and shutdown."""
    if settings.use_local_db:
        print("In-memory Bigtable mock ready")
        # Auto-seed if the database is empty
        if not bt._local_storage:
            print("Database empty, auto-seeding with test data...")
            from seed import seed_bigtable

            seed_bigtable(num_users=10, num_tickers=20)
    else:
        print("Bigtable initialized")
    rs.get_token_store()
    yield

    rs.cleanup()
    sql.cleanup()
    bt.cleanup()


app = FastAPI(
    title=settings.api_title,
    version=settings.api_version,
    description="""
## Trading Platform API

A high-performance trading platform API built with:
- **Bigtable** for all data storage (users, accounts, tickers, market data, orders, holdings, transactions)
- **Redis** for session state (refresh tokens, password reset tokens)

### Auth Endpoints
- `/auth` - Authentication (register/login/logout/refresh/me/password)

### User & Account Endpoints
- `/users` - User lookup by ID or email
- `/accounts` - Trading account balance management with optimistic locking
- `/tickers` - Stock ticker directory
- `/watchlists` - User's stock watchlists
- `/snapshots` - Cached market snapshots for leaderboards

### Market Data Endpoints
- `/market-data` - Real-time tick ingestion and historical data
- `/orders` - Order placement and matching engine polling
- `/holdings` - Portfolio holdings management
- `/transactions` - Deposits, trades, withdrawals (Ledger)

### Ledger
- `/api/ledger/summary` - P&amp;L and balances for a date range
- `/api/ledger/activity` - Filtered, sorted, paginated activity
- `/api/ledger/activity/{id}` - Single activity with execution details
    """,
    lifespan=lifespan,
    docs_url=None,  # Disable default Swagger UI
    redoc_url=None,  # Disable ReDoc
)

# Rate Limiting Setup
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

#FIXME: auth stores users in CloudSQL and users store users in Bigtable
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(accounts.router)
app.include_router(tickers.router)
app.include_router(watchlists.router)
app.include_router(snapshots.router)
app.include_router(market_data.router)
app.include_router(orders.router)
app.include_router(holdings.router)
app.include_router(transactions.router)
app.include_router(ledger.router)


@app.get("/", include_in_schema=False)
async def root():
    """Root endpoint redirects to API documentation."""
    return {"message": "Trading Platform API", "docs": "/docs"}


@app.get("/health", tags=["Health"])
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "version": settings.api_version}


@app.get("/docs", include_in_schema=False)
async def scalar_docs():
    """
    Scalar API Documentation.

    Serves modern, interactive API documentation using Scalar.
    """
    return HTMLResponse(
        content=f"""
<!DOCTYPE html>
<html>
<head>
    <title>{settings.api_title} - API Documentation</title>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <style>
        body {{
            margin: 0;
            padding: 0;
        }}
    </style>
</head>
<body>
    <script
        id="api-reference"
        data-url="/openapi.json"
        data-configuration='{{"theme": "kepler", "darkMode": true}}'
    ></script>
    <script src="https://cdn.jsdelivr.net/npm/@scalar/api-reference"></script>
</body>
</html>
        """,
        media_type="text/html",
    )


@app.get("/openapi.json", include_in_schema=False)
async def openapi_schema():
    """OpenAPI schema endpoint for Scalar."""
    return app.openapi()

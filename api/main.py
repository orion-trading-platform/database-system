"""Trading Platform API - Main Application."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from config import settings
from database import bigtable as bt
from database import cloudsql as sql
from routers import (
    accounts,
    holdings,
    market_data,
    orders,
    snapshots,
    tickers,
    transactions,
    users,
    watchlists,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup and shutdown."""
    # Startup - initialize database tables in local mode
    sql.init_db()

    if settings.use_local_db:
        print("Local SQLite database initialized")
        print("In-memory Bigtable mock ready")
    else:
        print("Cloud SQL initialized")
    yield
    # Shutdown - cleanup database connections
    sql.cleanup()
    bt.cleanup()


app = FastAPI(
    title=settings.api_title,
    version=settings.api_version,
    description="""
## Trading Platform API

A high-performance trading platform API built with:
- **Cloud SQL** (PostgreSQL) for relational data (users, accounts, tickers, watchlists, market snapshots)
- **Bigtable** for high-throughput time-series data (market data, orders, holdings, transactions)

### Cloud SQL Endpoints
- `/users` - User authentication and management
- `/accounts` - Trading account balance management with optimistic locking
- `/tickers` - Stock ticker directory
- `/watchlists` - User's stock watchlists
- `/snapshots` - Cached market snapshots for leaderboards

### Bigtable Endpoints  
- `/market-data` - Real-time tick ingestion and historical data
- `/orders` - Order placement and matching engine polling
- `/holdings` - Portfolio holdings management
- `/transactions` - Immutable transaction ledger
    """,
    lifespan=lifespan,
    docs_url=None,  # Disable default Swagger UI
    redoc_url=None,  # Disable ReDoc
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Cloud SQL routers
app.include_router(users.router)
app.include_router(accounts.router)
app.include_router(tickers.router)
app.include_router(watchlists.router)
app.include_router(snapshots.router)

# Include Bigtable routers
app.include_router(market_data.router)
app.include_router(orders.router)
app.include_router(holdings.router)
app.include_router(transactions.router)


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

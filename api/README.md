# Trading Platform API

A high-performance trading platform API built with FastAPI, Cloud SQL (PostgreSQL), and Bigtable.

## For Other Teams: Using This API

### Quick Start (Local Development)

The API runs in local development mode by default, using SQLite and in-memory storage instead of GCP services.

```bash
# Clone and enter the api directory
cd api

# Install dependencies
uv sync

# Seed the database with test data
uv run python seed.py

# Start the server
uv run uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/docs for interactive API documentation.

### Quick Start (Docker)

To run the API using Docker:

```bash
# Build and start the service
docker-compose up -d --build
```

The API will be available at http://localhost:8000/docs.


---

## For Contributors: Development Setup

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) package manager
- [ruff](https://docs.astral.sh/ruff/) linter (included in dev dependencies)

### Setup

```bash
# Clone the repository
git clone <repo-url>
cd 413-database-system/api

# Install all dependencies (including dev)
uv sync --all-extras

# Copy environment template
cp .env.example .env
```

### Development Workflow

```bash
# Start development server with hot reload
uv run uvicorn main:app --reload --port 8000

# Format code
ruff format .

# Lint code
ruff check .

# Run tests
uv run pytest
```

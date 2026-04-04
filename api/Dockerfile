FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Set working directory
WORKDIR /app

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Install dependencies
# --frozen: Sync with exact versions from uv.lock
# --no-cache: Avoid caching to keep image size small
RUN uv sync --frozen --no-cache --no-dev --no-install-project

# Copy the rest of the application
COPY . .

# Place the virtual environment in the path
ENV PATH="/app/.venv/bin:$PATH"

# Run the application
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]

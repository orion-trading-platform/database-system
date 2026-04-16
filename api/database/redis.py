# database/tokenstore.py
from __future__ import annotations

import os
import time
import subprocess
from abc import ABC, abstractmethod
from typing import Any

import redis

from config import settings

_store: "TokenStore | None" = None
_redis_client: Any = None


class TokenStore(ABC):
    @abstractmethod
    def setex(self, key: str, ttl_seconds: int, value: str) -> None: ...

    @abstractmethod
    def get(self, key: str) -> str | None: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def incr(self, key: str) -> int: ...


class RedisTokenStore(TokenStore):
    def __init__(self, client: redis.Redis):
        self._r = client

    def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        self._r.setex(key, ttl_seconds, value)

    def get(self, key: str) -> str | None:
        return self._r.get(key)

    def delete(self, key: str) -> None:
        self._r.delete(key)

    def incr(self, key: str) -> int:
        return int(self._r.incr(key))


class InMemoryTokenStore(TokenStore):
    """Dev-only TTL store (clears on restart, not shared across processes)."""

    def __init__(self):
        self._data: dict[str, tuple[float, str]] = {}

    def _gc(self, key: str) -> None:
        item = self._data.get(key)
        if not item:
            return
        exp, _ = item
        if exp <= time.time():
            self._data.pop(key, None)

    def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        self._data[key] = (time.time() + ttl_seconds, value)

    def get(self, key: str) -> str | None:
        self._gc(key)
        item = self._data.get(key)
        return item[1] if item else None

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def incr(self, key: str) -> int:
        item = self._data.get(key)
        current = int(item[1]) if item else 0
        new_val = current + 1
        self._data[key] = (float("inf"), str(new_val))
        return new_val


def _env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "y", "on")


def _want_redis() -> bool:
    # If USE_REDIS is not set, default to:
    # - local dev: False (in-memory)
    # - non-local: True (redis)
    if os.getenv("USE_REDIS") is None:
        return not settings.use_local_db
    return _env_bool("USE_REDIS", False)


def _redis_url() -> str:
    return os.getenv("REDIS_URL", "redis://localhost:6379/0")


def _try_connect_redis(url: str) -> redis.Redis | None:
    try:
        r = redis.Redis.from_url(url, decode_responses=True)
        r.ping()
        return r
    except Exception:
        return None


def _docker_available() -> bool:
    try:
        subprocess.run(
            ["docker", "--version"], check=True, capture_output=True, text=True
        )
        return True
    except Exception:
        return False


def _ensure_redis_via_docker() -> None:
    """
    Best-effort: start a local redis container if docker is available.
    No-op if docker isn't installed.
    """
    if not _docker_available():
        return

    name = os.getenv("REDIS_DOCKER_NAME", "tp-redis-dev")
    image = os.getenv("REDIS_DOCKER_IMAGE", "redis:7-alpine")
    port = os.getenv("REDIS_DOCKER_PORT", "6379")

    # If container exists, start it
    try:
        subprocess.run(
            ["docker", "start", name], check=False, capture_output=True, text=True
        )
    except Exception:
        pass

    # If it isn't running, run it
    # (docker run will fail if name exists; that's okay)
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "-p", f"{port}:6379", image],
        check=False,
        capture_output=True,
        text=True,
    )


def get_token_store() -> TokenStore:
    """
    Returns:
    - RedisTokenStore if enabled + reachable (and optionally auto-started)
    - otherwise InMemoryTokenStore
    """
    global _store, _redis_client
    if _store is not None:
        return _store

    if not _want_redis():
        _store = InMemoryTokenStore()
        print("TokenStore: InMemory (USE_REDIS=false or local default)")
        return _store

    url = _redis_url()

    client = _try_connect_redis(url)
    if client is None and _env_bool("AUTO_START_REDIS", False):
        _ensure_redis_via_docker()
        # retry a few times quickly
        for _ in range(10):
            time.sleep(0.3)
            client = _try_connect_redis(url)
            if client is not None:
                break

    if client is None:
        # Local dev: fall back rather than crash (easy onboarding)
        if settings.use_local_db:
            _store = InMemoryTokenStore()
            print(
                f"TokenStore: Redis unavailable at {url}; falling back to InMemory (local dev)."
            )
            return _store
        # Non-local: better to fail fast
        raise RuntimeError(f"Redis required but unavailable at {url}")

    _redis_client = client
    _store = RedisTokenStore(client)
    print(f"TokenStore: Redis connected at {url}")
    return _store


def cleanup() -> None:
    global _store, _redis_client
    _store = None
    _redis_client = None

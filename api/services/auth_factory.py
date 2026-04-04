"""Factory that returns the active AuthService implementation."""

from __future__ import annotations

from fastapi import Depends

from database.redis import TokenStore, get_token_store
from services.auth_service import AuthService


def _get_store() -> TokenStore:
    return get_token_store()


def get_auth_service(
    store: TokenStore = Depends(_get_store),
) -> AuthService:
    """FastAPI dependency that returns the configured AuthService."""
    from services.custom_auth_service import CustomAuthService

    return CustomAuthService(store=store)

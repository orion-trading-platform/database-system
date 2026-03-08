"""Factory that returns the active AuthService implementation given by AUTH_PROVIDER."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy.orm import Session

from config import settings
from database.cloudsql import get_db
from database.redis import TokenStore, get_token_store
from services.auth_service import AuthService


def _get_store() -> TokenStore:
    return get_token_store()


def get_auth_service(
    db: Session = Depends(get_db),
    store: TokenStore = Depends(_get_store),
) -> AuthService:
    """FastAPI dependency that returns the configured AuthService."""
    provider = settings.auth_provider.lower()

    if provider == "custom":
        from services.custom_auth_service import CustomAuthService

        return CustomAuthService(db=db, store=store)

    if provider == "supabase":
        from services.supabase_auth_service import SupabaseAuthService

        return SupabaseAuthService(db=db, store=store)

    raise RuntimeError(f"Unknown AUTH_PROVIDER: {provider!r}. Use 'supabase' or 'custom'.")

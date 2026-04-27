"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from config import settings
from services.auth_factory import get_auth_service
from services.auth_service import AuthService


def require_service_key(_request: Request) -> None:
    """Internal-only: valid X-Service-Key matching settings.service_auth_key."""
    if not settings.service_auth_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service key not configured",
        )
    if _request.headers.get("X-Service-Key") != settings.service_auth_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing service key",
        )


ServiceKeyDep = Annotated[None, Depends(require_service_key)]


async def require_auth_or_service_key(
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> str | None:
    """Returns user_id for Bearer auth, None for valid service key, raises 401 otherwise."""
    if (
        settings.service_auth_key
        and request.headers.get("X-Service-Key") == settings.service_auth_key
    ):
        return None
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
        )
    token = auth[len("Bearer ") :]
    user = svc.get_current_user(token)
    return user.user_id

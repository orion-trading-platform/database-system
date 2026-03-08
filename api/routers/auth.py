"""Auth router that delegates to the active AuthService."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel

from models.schemas import (
    RegisterRequest,
    LoginRequest,
    TokenPair,
    RefreshRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    UserRead,
)
from services.auth_service import AuthService, AuthUser
from services.auth_factory import get_auth_service

router = APIRouter(prefix="/auth", tags=["Auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")


# --- helpers ---

def _user_read(u: AuthUser) -> dict:
    """Convert an AuthUser dataclass into a dict matching the UserRead schema."""
    return {"user_id": u.user_id, "email": u.email, "created_at": u.created_at}


class GoogleLoginRequest(BaseModel):
    google_access_token: str


# --- endpoints ---


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest, svc: AuthService = Depends(get_auth_service)):
    user = svc.register(req.email, req.password)
    return _user_read(user)


@router.post("/login", response_model=TokenPair)
def login(req: LoginRequest, svc: AuthService = Depends(get_auth_service)):
    result = svc.login(req.email, req.password)
    return TokenPair(access_token=result.access_token, refresh_token=result.refresh_token)


@router.post("/login/google", response_model=TokenPair)
def login_google(req: GoogleLoginRequest, svc: AuthService = Depends(get_auth_service)):
    """Exchange a Google OAuth access token for our JWT token pair."""
    result = svc.login_with_google(req.google_access_token)
    return TokenPair(access_token=result.access_token, refresh_token=result.refresh_token)


@router.post("/token")
def token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    svc: AuthService = Depends(get_auth_service),
):
    """OAuth2-compatible token endpoint (for Swagger UI / tooling)."""
    result = svc.login(form_data.username, form_data.password)
    return {"access_token": result.access_token, "token_type": "bearer"}


@router.post("/refresh", response_model=TokenPair)
def refresh(req: RefreshRequest, svc: AuthService = Depends(get_auth_service)):
    result = svc.refresh(req.refresh_token)
    return TokenPair(access_token=result.access_token, refresh_token=result.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(req: RefreshRequest, svc: AuthService = Depends(get_auth_service)):
    svc.logout(req.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserRead)
def me(
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    user = svc.get_current_user(token)
    return _user_read(user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    req: ChangePasswordRequest,
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    svc.change_password(token, req.current_password, req.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    req: ForgotPasswordRequest,
    svc: AuthService = Depends(get_auth_service),
):
    svc.forgot_password(req.email)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    req: ResetPasswordRequest,
    svc: AuthService = Depends(get_auth_service),
):
    svc.reset_password(req.token, req.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

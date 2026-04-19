"""Auth router that delegates to the active AuthService."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel

from database.bigtable import (
    TABLE_ACCOUNTS,
    decode_float,
    decode_int,
    decode_string,
    parse_row_key,
    prefix_scan,
)
from models.schemas import (
    BalanceRead,
    RegisterRequest,
    LoginRequest,
    TokenPair,
    RefreshRequest,
    ChangePasswordRequest,
    SetPasswordRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    UserRead,
)
from services.auth_service import AuthService, AuthUser
from services.auth_factory import get_auth_service
from services.captcha import verify_recaptcha
from services.limiter import limiter
from config import settings

router = APIRouter(prefix="/auth", tags=["Auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")


# --- helpers ---


def _check_recaptcha(token: str | None) -> None:
    if settings.recaptcha_secret_key and not verify_recaptcha(token or ""):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "reCAPTCHA verification failed"
        )


def _user_read(u: AuthUser) -> dict:
    """Convert an AuthUser dataclass into a dict matching the UserRead schema."""
    return {
        "user_id": u.user_id,
        "email": u.email,
        "created_at": u.created_at,
        "has_password": u.has_password,
        "profile_picture_url": u.profile_picture_url,
    }


class GoogleLoginRequest(BaseModel):
    google_access_token: str


# --- endpoints ---


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def register(
    request: Request,
    response: Response,
    req: RegisterRequest,
    svc: AuthService = Depends(get_auth_service),
):
    _check_recaptcha(req.recaptcha_token)
    user = svc.register(req.email, req.password)
    return _user_read(user)


@router.post("/login", response_model=TokenPair)
@limiter.limit("10/minute")
def login(
    request: Request,
    response: Response,
    req: LoginRequest,
    svc: AuthService = Depends(get_auth_service),
):
    _check_recaptcha(req.recaptcha_token)
    result = svc.login(req.email, req.password)
    return TokenPair(
        access_token=result.access_token, refresh_token=result.refresh_token
    )


@router.post("/login/google", response_model=TokenPair)
def login_google(
    request: Request,
    response: Response,
    req: GoogleLoginRequest,
    svc: AuthService = Depends(get_auth_service),
):
    """Exchange a Google OAuth access token for our JWT token pair."""
    result = svc.login_with_google(req.google_access_token)
    return TokenPair(
        access_token=result.access_token, refresh_token=result.refresh_token
    )


@router.post("/token")
def token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    svc: AuthService = Depends(get_auth_service),
):
    """OAuth2-compatible token endpoint (for Swagger UI / tooling)."""
    result = svc.login(form_data.username, form_data.password)
    return {"access_token": result.access_token, "token_type": "bearer"}


@router.post("/refresh", response_model=TokenPair)
def refresh(
    request: Request,
    response: Response,
    req: RefreshRequest,
    svc: AuthService = Depends(get_auth_service),
):
    result = svc.refresh(req.refresh_token)
    return TokenPair(
        access_token=result.access_token, refresh_token=result.refresh_token
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    req: RefreshRequest,
    svc: AuthService = Depends(get_auth_service),
):
    svc.logout(req.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserRead)
def me(
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    user = svc.get_current_user(token)
    return _user_read(user)


@router.post("/set-password", status_code=status.HTTP_204_NO_CONTENT)
def set_password(
    request: Request,
    response: Response,
    req: SetPasswordRequest,
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    svc.set_password(token, req.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    request: Request,
    response: Response,
    req: ChangePasswordRequest,
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    svc.change_password(token, req.current_password, req.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("3/minute")
def forgot_password(
    request: Request,
    response: Response,
    req: ForgotPasswordRequest,
    svc: AuthService = Depends(get_auth_service),
):
    _check_recaptcha(req.recaptcha_token)
    svc.forgot_password(req.email)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    request: Request,
    response: Response,
    req: ResetPasswordRequest,
    svc: AuthService = Depends(get_auth_service),
):
    svc.reset_password(req.token, req.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _get_accounts_for_user(user_id: str) -> list[BalanceRead]:
    """Scan Bigtable accounts and return all accounts belonging to the given user."""
    rows = prefix_scan(TABLE_ACCOUNTS, b"account#")
    accounts = []
    for row_key, data in rows:
        if decode_string(data.get("user_id", b"")) == user_id:
            parts = parse_row_key(row_key)
            account_id = parts[1]
            accounts.append(
                BalanceRead(
                    account_id=account_id,
                    balance=decode_float(data.get("balance", b"\x00" * 8)),
                    currency=decode_string(data.get("currency", b"USD")),
                    version=decode_int(data.get("version", b"\x00" * 8)),
                )
            )
    return accounts


@router.get("/me/accounts", response_model=list[BalanceRead])
def me_accounts(
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    user = svc.get_current_user(token)
    return _get_accounts_for_user(user.user_id)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    token: str = Depends(oauth2_scheme),
    svc: AuthService = Depends(get_auth_service),
):
    svc.delete_user(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

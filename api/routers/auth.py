from __future__ import annotations

from config import settings
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import resend
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks, Response
from fastapi.security import OAuth2PasswordBearer
from fastapi.security import OAuth2PasswordRequestForm
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from database.cloudsql import get_db
from database import redis
from database.redis import TokenStore
from models.sql_models import User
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

router = APIRouter(prefix="/auth", tags=["Auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

# --- Argon2 (argon2-cffi backend via passlib) ---
# Requires: uv pip install argon2-cffi passlib
pwd_context = CryptContext(
    schemes=["argon2"],
    deprecated="auto",
    # Optional tuning (uncomment if you want)
    # argon2__time_cost=2,
    # argon2__memory_cost=102400,  # KiB (100 MiB)
    # argon2__parallelism=8,
)

ACCESS_SECRET_KEY = settings.access_secret_key
REFRESH_SECRET_KEY = settings.refresh_secret_key
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes
REFRESH_TOKEN_EXPIRE_DAYS = settings.refresh_token_expire_days
RESET_TOKEN_EXPIRE_MINUTES = settings.reset_token_expire_minutes
RESEND_API_KEY = settings.resend_api_key
RESET_PASSWORD_URL = settings.reset_password_url
FROM_EMAIL = settings.from_email


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_context.verify(plain_password, password_hash)


def get_store() -> TokenStore:
    """
    FastAPI dependency for the token store.
    - In docker/dev with Redis: RedisTokenStore
    - In local mode (if you implemented fallback): InMemoryTokenStore
    """
    return redis.get_token_store()


def norm_email(email: str) -> str:
    # Normalize consistently across register/login/forgot-password lookups
    return email.strip().lower()


def _debug_db(db: Session, where: str) -> None:
    """
    Temporary debug helper to confirm which DB this request is using.
    Prints the bound engine/URL and a request tag so you can compare outputs.
    """
    try:
        bind = db.get_bind()
        url = getattr(bind, "url", None)
        print(f"[DB DEBUG] {where} bind={bind!r}")
        if url is not None:
            print(f"[DB DEBUG] {where} url={url}")
    except Exception as e:
        print(f"[DB DEBUG] {where} failed to inspect bind: {e!r}")


def get_user_by_email(db: Session, email: str) -> User | None:
    email = norm_email(email)
    return db.query(User).filter(User.email == email).first()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.user_id == user_id).first()


def create_access_token(*, user_id: int) -> str:
    exp = _now() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "exp": exp,
        "iat": _now(),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, ACCESS_SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(*, user_id: int) -> tuple[str, str, int]:
    """
    Returns (refresh_token, jti, ttl_seconds)
    """
    jti = uuid4().hex
    exp_dt = _now() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    ttl = int((exp_dt - _now()).total_seconds())

    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "exp": exp_dt,
        "iat": _now(),
        "jti": jti,
    }
    token = jwt.encode(payload, REFRESH_SECRET_KEY, algorithm=ALGORITHM)
    return token, jti, ttl


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, ACCESS_SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token"
        )
    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token"
        )
    return payload


def decode_refresh_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, REFRESH_SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    return payload


def require_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    payload = decode_access_token(token)
    user_id = int(payload["sub"])
    user = get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found"
        )
    return user


# -------- endpoints --------


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    _debug_db(db, "REGISTER")

    email = norm_email(req.email)
    if get_user_by_email(db, email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already registered"
        )

    user = User(email=email, password_hash=hash_password(req.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenPair)
def login(
    req: LoginRequest,
    db: Session = Depends(get_db),
    store: TokenStore = Depends(get_store),
):
    _debug_db(db, "LOGIN")

    email = norm_email(req.email)
    user = get_user_by_email(db, email)
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    access_token = create_access_token(user_id=user.user_id)
    refresh_token, jti, ttl = create_refresh_token(user_id=user.user_id)

    # Store only a hash of the refresh token. Keyed by jti.
    store.setex(f"rt:{jti}", ttl, sha256_hex(refresh_token))

    return TokenPair(access_token=access_token, refresh_token=refresh_token)


@router.post("/token")
def token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    store: TokenStore = Depends(get_store),
):
    # NOTE: form_data.username is what OAuth2 calls it.
    # If you want to treat it as email:
    email = norm_email(form_data.username)
    user = get_user_by_email(db, email)
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )

    access_token = create_access_token(user_id=user.user_id)
    refresh_token, jti, ttl = create_refresh_token(user_id=user.user_id)
    store.setex(f"rt:{jti}", ttl, sha256_hex(refresh_token))

    # OAuth2 expects token_type
    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/refresh", response_model=TokenPair)
def refresh(
    req: RefreshRequest,
    db: Session = Depends(get_db),
    store: TokenStore = Depends(get_store),
):
    _debug_db(db, "REFRESH")

    payload = decode_refresh_token(req.refresh_token)
    user_id = int(payload["sub"])
    jti = payload.get("jti")
    if not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    stored_hash = store.get(f"rt:{jti}")
    if not stored_hash or stored_hash != sha256_hex(req.refresh_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token revoked or expired",
        )

    # Rotation: invalidate old, mint new
    store.delete(f"rt:{jti}")

    access_token = create_access_token(user_id=user_id)
    new_refresh, new_jti, ttl = create_refresh_token(user_id=user_id)
    store.setex(f"rt:{new_jti}", ttl, sha256_hex(new_refresh))

    return TokenPair(access_token=access_token, refresh_token=new_refresh)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(req: RefreshRequest, store: TokenStore = Depends(get_store)):
    payload = decode_refresh_token(req.refresh_token)
    jti = payload.get("jti")
    if not jti:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    # Best-effort revoke: delete the key.
    store.delete(f"rt:{jti}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserRead)
def me(current_user: User = Depends(require_current_user)):
    return current_user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    req: ChangePasswordRequest,
    current_user: User = Depends(require_current_user),
    db: Session = Depends(get_db),
):
    _debug_db(db, "CHANGE_PASSWORD")

    if not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect password"
        )

    current_user.password_hash = hash_password(req.new_password)
    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


def send_reset_email_stub(email: str, token: str):
    """Send password reset email using Resend."""
    if not RESEND_API_KEY:
        print(
            f"[RESET EMAIL to {email}] RESEND_API_KEY not configured, skipping email send"
        )
        print(f"[RESET TOKEN] {token}")
        return

    resend.api_key = RESEND_API_KEY
    reset_url = f"{RESET_PASSWORD_URL}?token={token}"

    try:
        resend.Emails.send(
            {
                "from": FROM_EMAIL,
                "to": email,
                "subject": "Reset Your Password",
                "html": f"""
                <h1>Password Reset Request</h1>
                <p>Click the link below to reset your password. This link expires in {RESET_TOKEN_EXPIRE_MINUTES} minutes.</p>
                <p><a href="{reset_url}">Reset Password</a></p>
                <p>If you didn't request a password reset, please ignore this email.</p>
                """,
            }
        )
        print(f"[RESET EMAIL] Successfully sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] Failed to send email to {email}: {str(e)}")


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    req: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    store: TokenStore = Depends(get_store),
):
    _debug_db(db, "FORGOT_PASSWORD")

    # Always return 202 to prevent user enumeration (response doesn't reveal existence)
    email = norm_email(req.email)
    user = get_user_by_email(db, email)

    if user:
        raw_token = secrets.token_urlsafe(48)
        token_hash = sha256_hex(raw_token)
        ttl = RESET_TOKEN_EXPIRE_MINUTES * 60

        # Store user_id keyed by hashed token with TTL
        store.setex(f"pr:{token_hash}", ttl, str(user.user_id))

        background.add_task(send_reset_email_stub, user.email, raw_token)
    else:
        # Keep logs generic in production; helpful during debugging.
        print(f"[RESET DEBUG] Forgot password requested for unknown email: {email}")

    # Return empty 202 (no "null" body)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    req: ResetPasswordRequest,
    db: Session = Depends(get_db),
    store: TokenStore = Depends(get_store),
):
    _debug_db(db, "RESET_PASSWORD")

    token_hash = sha256_hex(req.token)
    user_id_str = store.get(f"pr:{token_hash}")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    user = get_user_by_id(db, int(user_id_str))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid reset token"
        )

    user.password_hash = hash_password(req.new_password)
    db.commit()

    # one-time use
    store.delete(f"pr:{token_hash}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

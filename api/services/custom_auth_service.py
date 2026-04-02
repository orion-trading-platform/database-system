"""Self-hosted auth service implementation (use AUTH_PROVIDER=custom)."""

from __future__ import annotations

from config import settings
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import requests
from fastapi import HTTPException, status
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from database.redis import TokenStore
from models.sql_models import User
from services.auth_service import AuthService, AuthUser, TokenPairResult
from services.email_service import send_password_reset_email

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

# Dummy hash for timing-safe login (pre-computed Argon2 hash of 'dummy_password')
DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$E4IQwngv5VxrLeV8j3FOiQ$VpgI2T9s7ljR4ILMfmNZ8j82ycE/8RaA6lG+JkgTzG8"

ACCESS_SECRET = settings.access_secret_key
REFRESH_SECRET = settings.refresh_secret_key
ALGORITHM = "HS256"
ACCESS_TTL = timedelta(minutes=settings.access_token_expire_minutes)
REFRESH_TTL = timedelta(days=settings.refresh_token_expire_days)
RESET_TTL_MINUTES = settings.reset_token_expire_minutes


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _norm(email: str) -> str:
    return email.strip().lower()


def _to_auth_user(user: User) -> AuthUser:
    return AuthUser(
        user_id=user.user_id,
        email=user.email,
        created_at=user.created_at.isoformat(),
    )


def _mint_access(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "type": "access",
        "exp": _now() + ACCESS_TTL,
        "iat": _now(),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, ACCESS_SECRET, algorithm=ALGORITHM)


def _mint_refresh(user_id: int) -> tuple[str, str, int]:
    jti = uuid4().hex
    exp = _now() + REFRESH_TTL
    ttl = int(REFRESH_TTL.total_seconds())
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "exp": exp,
        "iat": _now(),
        "jti": jti,
    }
    token = jwt.encode(payload, REFRESH_SECRET, algorithm=ALGORITHM)
    return token, jti, ttl


def _decode_access(token: str) -> dict:
    try:
        payload = jwt.decode(token, ACCESS_SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token")
    if payload.get("type") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid access token")
    return payload


def _decode_refresh(token: str) -> dict:
    try:
        payload = jwt.decode(token, REFRESH_SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    if payload.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    return payload


def _validate_password(password: str) -> None:
    """
    Enforce password length constraints.
    
    NIST SP 800-63B: Recommends minimum 12 characters for passwords without MFA,
    or 8 characters with MFA enabled. We enforce 8-char minimum as a reasonable
    baseline, with the assumption MFA may be added later. Maximum of 128 chars
    prevents hash DoS attacks.
    
    Raises HTTPException (400) if password is invalid.
    """
    if not password or len(password) < 8:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Password must be 8-128 characters"
        )
    if len(password) > 128:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Password must be 8-128 characters"
        )


class CustomAuthService(AuthService):
    """JWT + Argon2 auth backed by the local SQL database and Redis/in-memory token store."""

    def __init__(self, db: Session, store: TokenStore):
        self._db = db
        self._store = store

    # -- helpers --

    def _user_by_email(self, email: str) -> User | None:
        return self._db.query(User).filter(User.email == _norm(email)).first()

    def _user_by_id(self, uid: int) -> User | None:
        return self._db.query(User).filter(User.user_id == uid).first()

    def _issue_tokens(self, user_id: int) -> TokenPairResult:
        access = _mint_access(user_id)
        refresh, jti, ttl = _mint_refresh(user_id)
        # Store only a hash of the refresh token. Keyed by jti.
        self._store.setex(f"rt:{jti}", ttl, _sha256(refresh))
        return TokenPairResult(access_token=access, refresh_token=refresh)

    # -- interface --

    def register(self, email: str, password: str) -> AuthUser:
        email = _norm(email)
        _validate_password(password)
        if self._user_by_email(email):
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

        user = User(email=email, password_hash=pwd_context.hash(password))
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        return _to_auth_user(user)

    def login(self, email: str, password: str) -> TokenPairResult:
        user = self._user_by_email(email)
        # Use dummy hash for timing safety when user doesn't exist
        hash_to_verify = user.password_hash if user else DUMMY_HASH
        # Always perform verification to maintain consistent timing
        password_valid = pwd_context.verify(password, hash_to_verify)
        
        if not user or not password_valid:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
        return self._issue_tokens(user.user_id)

    def login_with_google(self, google_access_token: str) -> TokenPairResult:
        # Fetch profile from Google
        resp = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {google_access_token}"},
            timeout=10,
        )
        if resp.status_code != 200:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid Google token")

        info = resp.json()
        google_email = _norm(info.get("email", ""))
        if not google_email:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google account has no email")

        # Find-or-create the local user
        user = self._user_by_email(google_email)
        if not user:
            # Auto-register (no password, they must use Google or we can have them set one in  later)
            user = User(email=google_email, password_hash="GOOGLE_OAUTH_NO_PASSWORD")
            self._db.add(user)
            self._db.commit()
            self._db.refresh(user)

        return self._issue_tokens(user.user_id)

    def refresh(self, refresh_token: str) -> TokenPairResult:
        payload = _decode_refresh(refresh_token)
        user_id = int(payload["sub"])
        jti = payload.get("jti")
        if not jti:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

        stored = self._store.get(f"rt:{jti}")
        if not stored or stored != _sha256(refresh_token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token revoked or expired")

        # Rotation: invalidate old, mint new
        self._store.delete(f"rt:{jti}")
        return self._issue_tokens(user_id)

    def logout(self, refresh_token: str) -> None:
        payload = _decode_refresh(refresh_token)
        jti = payload.get("jti")
        if jti:
            # Best-effort revoke: delete the key.
            self._store.delete(f"rt:{jti}")

    def get_current_user(self, access_token: str) -> AuthUser:
        payload = _decode_access(access_token)
        user = self._user_by_id(int(payload["sub"]))
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        return _to_auth_user(user)

    def change_password(
        self, access_token: str, current_password: str, new_password: str
    ) -> None:
        payload = _decode_access(access_token)
        user = self._user_by_id(int(payload["sub"]))
        if not user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        if not pwd_context.verify(current_password, user.password_hash):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password")
        _validate_password(new_password)
        user.password_hash = pwd_context.hash(new_password)
        self._db.commit()

    def forgot_password(self, email: str) -> None:
        user = self._user_by_email(email)
        if not user:
            print(f"[RESET DEBUG] Forgot password requested for unknown email: {_norm(email)}")
            return  # Silent — don't reveal whether the email exists

        raw_token = secrets.token_urlsafe(48)
        token_hash = _sha256(raw_token)
        ttl = RESET_TTL_MINUTES * 60
        # Store user_id keyed by hashed token with TTL
        self._store.setex(f"pr:{token_hash}", ttl, str(user.user_id))
        send_password_reset_email(user.email, raw_token)

    def reset_password(self, token: str, new_password: str) -> None:
        token_hash = _sha256(token)
        uid_str = self._store.get(f"pr:{token_hash}")
        if not uid_str:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired reset token")

        user = self._user_by_id(int(uid_str))
        if not user:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid reset token")

        _validate_password(new_password)
        user.password_hash = pwd_context.hash(new_password)
        self._db.commit()
        # One-time use
        self._store.delete(f"pr:{token_hash}")

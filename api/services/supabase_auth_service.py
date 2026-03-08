"""Supabase-backed auth service implementation (use AUTH_PROVIDER=supabase)."""

from __future__ import annotations

from config import settings
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import requests
import resend
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from supabase import create_client, Client

from database.redis import TokenStore
from models.sql_models import User
from services.auth_service import AuthService, AuthUser, TokenPairResult

ACCESS_SECRET = settings.access_secret_key
REFRESH_SECRET = settings.refresh_secret_key
ALGORITHM = "HS256"
ACCESS_TTL = timedelta(minutes=settings.access_token_expire_minutes)
REFRESH_TTL = timedelta(days=settings.refresh_token_expire_days)
RESET_TTL_MINUTES = settings.reset_token_expire_minutes
RESEND_API_KEY = settings.resend_api_key
RESET_PASSWORD_URL = settings.reset_password_url
FROM_EMAIL = settings.from_email

# Sentinel password_hash for Supabase-managed users.
# Passwords are stored in Supabase, not our DB — this value ensures
# pwd_context.verify() can never accidentally match.
SUPABASE_MANAGED_PASSWORD = "SUPABASE_MANAGED_NO_LOCAL_PASSWORD"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _norm(email: str) -> str:
    return email.strip().lower()


def _mint_access(user_id: int, email: str) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "exp": _now() + ACCESS_TTL,
        "iat": _now(),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, ACCESS_SECRET, algorithm=ALGORITHM)


def _mint_refresh(user_id: int, email: str = "") -> tuple[str, str, int]:
    jti = uuid4().hex
    ttl = int(REFRESH_TTL.total_seconds())
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "refresh",
        "exp": _now() + REFRESH_TTL,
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


def _new_supabase_client() -> Client:
    """Create a fresh Supabase client with the service_role key."""
    return create_client(settings.supabase_url, settings.supabase_service_role_key)


class SupabaseAuthService(AuthService):
    """Auth service backed by Supabase Auth + our own JWT minting."""

    def __init__(self, db: Session, store: TokenStore):
        self._db = db
        self._store = store
        # Admin client — NEVER call sign_in_with_password on this.
        # The SDK mutates its Authorization header after sign-in,
        # which breaks all subsequent admin API calls.
        self._admin_client: Client = _new_supabase_client()

    # -- helpers --

    def _find_or_create_local_user(self, email: str) -> User:
        """Ensure a row exists in our User table for this email."""
        email = _norm(email)
        user = self._db.query(User).filter(User.email == email).first()
        if not user:
            user = User(email=email, password_hash=SUPABASE_MANAGED_PASSWORD)
            self._db.add(user)
            self._db.commit()
            self._db.refresh(user)
        return user

    def _issue_tokens(self, user_id: int, email: str) -> TokenPairResult:
        access = _mint_access(user_id, email)
        refresh, jti, ttl = _mint_refresh(user_id, email)
        self._store.setex(f"rt:{jti}", ttl, _sha256(refresh))
        return TokenPairResult(access_token=access, refresh_token=refresh)

    def _to_auth_user(self, user: User) -> AuthUser:
        return AuthUser(
            user_id=user.user_id,
            email=user.email,
            created_at=user.created_at.isoformat() if user.created_at else _now().isoformat(),
        )

    def _find_supa_user_by_email(self, email: str):
        """Find a Supabase user by email. Returns the Supabase user object or None."""
        try:
            users = self._admin_client.auth.admin.list_users()
            for u in users:
                if hasattr(u, "email") and u.email and u.email.lower() == _norm(email):
                    return u
        except Exception:
            pass
        return None

    # -- interface --

    def register(self, email: str, password: str) -> AuthUser:
        email = _norm(email)

        # Check our DB first for duplicate
        existing = self._db.query(User).filter(User.email == email).first()
        if existing:
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

        # Create in Supabase
        try:
            self._admin_client.auth.admin.create_user(
                {"email": email, "password": password, "email_confirm": True}
            )
        except Exception as e:
            msg = str(e).lower()
            if "already" in msg or "duplicate" in msg or "exists" in msg:
                raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Registration failed: {e}")

        # Create canonical local user row
        user = self._find_or_create_local_user(email)
        return self._to_auth_user(user)

    def login(self, email: str, password: str) -> TokenPairResult:
        # Use a throwaway client so sign_in doesn't corrupt the admin client
        login_client = _new_supabase_client()
        try:
            login_client.auth.sign_in_with_password(
                {"email": _norm(email), "password": password}
            )
        except Exception:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")

        # Ensure local user row exists and use its user_id
        user = self._find_or_create_local_user(email)
        return self._issue_tokens(user.user_id, user.email)

    def login_with_google(self, google_access_token: str) -> TokenPairResult:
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

        try:
            # Check if user exists in Supabase
            supa_user = self._find_supa_user_by_email(google_email)

            if not supa_user:
                # Create in Supabase (no password — Google-only)
                self._admin_client.auth.admin.create_user(
                    {
                        "email": google_email,
                        "email_confirm": True,
                        "user_metadata": {
                            "name": info.get("name", ""),
                            "picture": info.get("picture", ""),
                            "provider": "google",
                        },
                    }
                )

            # Ensure local user row exists and use its user_id
            user = self._find_or_create_local_user(google_email)
            return self._issue_tokens(user.user_id, user.email)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, f"Google login failed: {e}"
            )

    def refresh(self, refresh_token: str) -> TokenPairResult:
        payload = _decode_refresh(refresh_token)
        user_id = int(payload["sub"])
        email = payload.get("email", "")
        jti = payload.get("jti")
        if not jti:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

        stored = self._store.get(f"rt:{jti}")
        if not stored or stored != _sha256(refresh_token):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Refresh token revoked or expired"
            )

        self._store.delete(f"rt:{jti}")
        return self._issue_tokens(user_id, email)

    def logout(self, refresh_token: str) -> None:
        payload = _decode_refresh(refresh_token)
        jti = payload.get("jti")
        if jti:
            self._store.delete(f"rt:{jti}")

    def get_current_user(self, access_token: str) -> AuthUser:
        payload = _decode_access(access_token)
        user_id = int(payload["sub"])
        email = payload.get("email", "")

        # Look up from our local DB for accurate created_at
        user = self._db.query(User).filter(User.user_id == user_id).first()
        if user:
            return self._to_auth_user(user)

        # Fallback if DB row somehow missing (shouldn't happen)
        return AuthUser(
            user_id=user_id,
            email=email,
            created_at=_now().isoformat(),
        )

    def change_password(
        self, access_token: str, current_password: str, new_password: str
    ) -> None:
        payload = _decode_access(access_token)
        email = payload.get("email", "")

        if not email:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")

        # Verify current password with a throwaway client
        verify_client = _new_supabase_client()
        try:
            verify_client.auth.sign_in_with_password(
                {"email": email, "password": current_password}
            )
        except Exception:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password")

        # Find Supabase user by email for the admin API call
        supa_user = self._find_supa_user_by_email(email)
        if not supa_user:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")

        # Update via admin client (uncontaminated)
        try:
            self._admin_client.auth.admin.update_user_by_id(
                supa_user.id, {"password": new_password}
            )
        except Exception as e:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"Password update failed: {e}"
            )

    def forgot_password(self, email: str) -> None:
        """Generate our own reset token, store in Redis, send via Resend."""
        email = _norm(email)

        # Check if user exists in Supabase
        supa_user = self._find_supa_user_by_email(email)

        if not supa_user:
            print(f"[RESET DEBUG] Forgot password requested for unknown email: {email}")
            return  # Silent — don't reveal whether the email exists

        raw_token = secrets.token_urlsafe(48)
        token_hash = _sha256(raw_token)
        ttl = RESET_TTL_MINUTES * 60

        # Store email (not user_id) so reset_password can look up the Supabase user
        self._store.setex(f"pr:{token_hash}", ttl, email)
        _send_reset_email(email, raw_token)

    def reset_password(self, token: str, new_password: str) -> None:
        """Verify our own reset token, then update password via Supabase admin API."""
        token_hash = _sha256(token)
        email = self._store.get(f"pr:{token_hash}")
        if not email:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Invalid or expired reset token"
            )

        # Find the Supabase user by email for the admin API call
        supa_user = self._find_supa_user_by_email(email)
        if not supa_user:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid reset token")

        try:
            self._admin_client.auth.admin.update_user_by_id(
                supa_user.id, {"password": new_password}
            )
        except Exception as e:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"Password update failed: {e}"
            )

        # One-time use
        self._store.delete(f"pr:{token_hash}")


# ---- email helper ----


def _send_reset_email(email: str, token: str) -> None:
    if not RESEND_API_KEY:
        print(f"[RESET EMAIL to {email}] RESEND_API_KEY not configured, skipping")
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
                <p>Click the link below to reset your password.
                   This link expires in {RESET_TTL_MINUTES} minutes.</p>
                <p><a href="{reset_url}">Reset Password</a></p>
                <p>If you didn't request this, please ignore this email.</p>
                """,
            }
        )
        print(f"[RESET EMAIL] Successfully sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] {e}")

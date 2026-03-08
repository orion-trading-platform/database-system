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
from supabase import create_client, Client

from database.redis import TokenStore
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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _mint_access(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "type": "access",
        "exp": _now() + ACCESS_TTL,
        "iat": _now(),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, ACCESS_SECRET, algorithm=ALGORITHM)


def _mint_refresh(user_id: str, email: str = "") -> tuple[str, str, int]:
    jti = uuid4().hex
    ttl = int(REFRESH_TTL.total_seconds())
    payload = {
        "sub": user_id,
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

    def __init__(self, store: TokenStore):
        self._store = store
        # Admin client — NEVER call sign_in_with_password on this.
        # The SDK mutates its Authorization header after sign-in,
        # which breaks all subsequent admin API calls.
        self._admin_client: Client = _new_supabase_client()

    # -- helpers --

    def _issue_tokens(self, user_id: str, email: str) -> TokenPairResult:
        access = _mint_access(user_id, email)
        refresh, jti, ttl = _mint_refresh(user_id, email)
        self._store.setex(f"rt:{jti}", ttl, _sha256(refresh))
        return TokenPairResult(access_token=access, refresh_token=refresh)

    @staticmethod
    def _supa_user_to_auth_user(supa_user) -> AuthUser:
        """Convert a Supabase user object to our AuthUser dataclass."""
        created = supa_user.created_at or _now().isoformat()
        return AuthUser(
            user_id=abs(hash(supa_user.id)) % (2**31),
            email=supa_user.email,
            created_at=str(created),
        )

    # -- interface --

    def register(self, email: str, password: str) -> AuthUser:
        try:
            res = self._admin_client.auth.admin.create_user(
                {"email": email.strip().lower(), "password": password, "email_confirm": True}
            )
        except Exception as e:
            msg = str(e).lower()
            if "already" in msg or "duplicate" in msg or "exists" in msg:
                raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Registration failed: {e}")

        return self._supa_user_to_auth_user(res.user)

    def login(self, email: str, password: str) -> TokenPairResult:
        # Use a throwaway client so sign_in doesn't corrupt the admin client
        login_client = _new_supabase_client()
        try:
            res = login_client.auth.sign_in_with_password(
                {"email": email.strip().lower(), "password": password}
            )
        except Exception:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")

        supa_user = res.user
        return self._issue_tokens(supa_user.id, supa_user.email)

    def login_with_google(self, google_access_token: str) -> TokenPairResult:
        resp = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {google_access_token}"},
            timeout=10,
        )
        if resp.status_code != 200:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid Google token")

        info = resp.json()
        google_email = info.get("email", "").strip().lower()
        if not google_email:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Google account has no email")

        try:
            users_response = self._admin_client.auth.admin.list_users()
            existing = None
            for u in users_response:
                if hasattr(u, "email") and u.email and u.email.lower() == google_email:
                    existing = u
                    break

            if existing:
                return self._issue_tokens(existing.id, existing.email)

            res = self._admin_client.auth.admin.create_user(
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
            return self._issue_tokens(res.user.id, res.user.email)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, f"Google login failed: {e}"
            )

    def refresh(self, refresh_token: str) -> TokenPairResult:
        payload = _decode_refresh(refresh_token)
        user_id = payload["sub"]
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
        supa_uid = payload["sub"]
        email = payload.get("email", "")

        return AuthUser(
            user_id=abs(hash(supa_uid)) % (2**31),
            email=email,
            created_at=_now().isoformat(),
        )

    def change_password(
        self, access_token: str, current_password: str, new_password: str
    ) -> None:
        payload = _decode_access(access_token)
        supa_uid = payload["sub"]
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

        # Update via admin client (uncontaminated)
        try:
            self._admin_client.auth.admin.update_user_by_id(
                supa_uid, {"password": new_password}
            )
        except Exception as e:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"Password update failed: {e}"
            )

    def forgot_password(self, email: str) -> None:
        """Generate our own reset token, store in Redis, send via Resend (same as CustomAuthService)."""
        email = email.strip().lower()

        # Check if user exists in Supabase (without revealing to caller)
        try:
            users = self._admin_client.auth.admin.list_users()
            found = any(
                hasattr(u, "email") and u.email and u.email.lower() == email
                for u in users
            )
        except Exception:
            found = False

        if not found:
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

        # Find the Supabase user by email
        try:
            users = self._admin_client.auth.admin.list_users()
            supa_user = None
            for u in users:
                if hasattr(u, "email") and u.email and u.email.lower() == email.lower():
                    supa_user = u
                    break
        except Exception:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "Failed to look up user"
            )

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

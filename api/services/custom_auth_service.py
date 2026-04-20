"""Self-hosted auth service implementation backed by Bigtable."""

from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone, UTC
from uuid import uuid4

import jwt
import requests
from fastapi import HTTPException, status
from passlib.context import CryptContext

from config import settings
from database.bigtable import (
    TABLE_ACCOUNTS,
    TABLE_USERS,
    create_row_key,
    decode_int,
    decode_string,
    delete_row,
    read_row,
    write_row,
)
from database.redis import TokenStore
from services.auth_service import AuthService, AuthUser, TokenPairResult
from services.email_service import (
    send_password_reset_email,
    send_welcome_email,
    send_password_reset_confirmation_email,
    send_user_deleted_email,
)

pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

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


def _data_to_auth_user(user_id: str, data: dict) -> AuthUser:
    created_at_us = decode_int(data.get("created_at", b"\x00" * 8))
    created_at = datetime.fromtimestamp(created_at_us / 1_000_000, tz=UTC).isoformat()
    password_hash = decode_string(data.get("password_hash", b""))
    picture_url = decode_string(data.get("profile_picture_url", b"")) or None
    return AuthUser(
        user_id=user_id,
        email=decode_string(data.get("email", b"")),
        created_at=created_at,
        has_password=bool(password_hash)
        and password_hash != "GOOGLE_OAUTH_NO_PASSWORD",
        profile_picture_url=picture_url,
    )


def _mint_access(user_id: str, ver: int = 0) -> str:
    payload = {
        "sub": user_id,
        "type": "access",
        "exp": _now() + ACCESS_TTL,
        "iat": _now(),
        "jti": uuid4().hex,
        "ver": ver,
    }
    return jwt.encode(payload, ACCESS_SECRET, algorithm=ALGORITHM)


def _mint_refresh(user_id: str, ver: int = 0) -> tuple[str, str, int]:
    jti = uuid4().hex
    exp = _now() + REFRESH_TTL
    ttl = int(REFRESH_TTL.total_seconds())
    payload = {
        "sub": user_id,
        "type": "refresh",
        "exp": exp,
        "iat": _now(),
        "jti": jti,
        "ver": ver,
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
    if not password or len(password) < 8:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Password must be 8-128 characters"
        )
    if len(password) > 128:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Password must be 8-128 characters"
        )


class CustomAuthService(AuthService):
    """JWT + Argon2 auth backed by Bigtable (users table) and Redis (token store)."""

    def __init__(self, store: TokenStore):
        self._store = store

    def _user_by_email(self, email: str) -> tuple[str, dict] | None:
        email_key = f"user_email#{email}".encode()
        index_data = read_row(TABLE_USERS, email_key)
        if not index_data:
            return None
        uid = decode_string(index_data.get("user_id", b""))
        user_key = create_row_key("user", uid)
        data = read_row(TABLE_USERS, user_key)
        if not data:
            return None
        return uid, data

    def _user_by_id(self, uid: str) -> dict | None:
        user_key = create_row_key("user", uid)
        return read_row(TABLE_USERS, user_key)

    def _issue_tokens(self, user_id: str) -> TokenPairResult:
        ver = int(self._store.get(f"uv:{user_id}") or 0)
        access = _mint_access(user_id, ver)
        refresh, jti, ttl = _mint_refresh(user_id, ver)
        self._store.setex(f"rt:{jti}", ttl, _sha256(refresh))
        return TokenPairResult(access_token=access, refresh_token=refresh)

    def _check_version(self, payload: dict) -> None:
        user_id = payload["sub"]
        token_ver = int(payload.get("ver", 0))
        current_ver = int(self._store.get(f"uv:{user_id}") or 0)
        if token_ver != current_ver:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token invalidated")

    def register(self, email: str, password: str) -> AuthUser:
        email = _norm(email)
        _validate_password(password)

        email_key = f"user_email#{email}".encode()
        if read_row(TABLE_USERS, email_key):
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

        user_id = str(int(time.time() * 1_000_000))
        created_at = int(user_id)

        user_key = create_row_key("user", user_id)
        write_row(
            TABLE_USERS,
            user_key,
            {
                "email": email,
                "password_hash": pwd_context.hash(password),
                "created_at": created_at,
            },
        )
        write_row(TABLE_USERS, email_key, {"user_id": user_id})
        write_row(
            TABLE_ACCOUNTS,
            create_row_key("account", user_id),
            {"user_id": user_id, "balance": 0.0, "currency": "USD", "version": 0},
        )
        send_welcome_email(email)

        return AuthUser(
            user_id=user_id,
            email=email,
            created_at=datetime.fromtimestamp(
                created_at / 1_000_000, tz=UTC
            ).isoformat(),
        )

    def login(self, email: str, password: str) -> TokenPairResult:
        result = self._user_by_email(_norm(email))
        hash_to_verify = (
            decode_string(result[1].get("password_hash", b"")) if result else DUMMY_HASH
        )
        password_valid = pwd_context.verify(password, hash_to_verify)

        if not result or not password_valid:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Incorrect email or password"
            )
        uid, _ = result
        return self._issue_tokens(uid)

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
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Google account has no email"
            )
        picture_url = info.get("picture", "")

        result = self._user_by_email(google_email)
        if result:
            uid, data = result
            # Update picture URL on every Google login (re-write full row to work in local mode)
            user_key = create_row_key("user", uid)
            write_row(
                TABLE_USERS,
                user_key,
                {
                    "email": decode_string(data.get("email", b"")),
                    "password_hash": decode_string(data.get("password_hash", b"")),
                    "created_at": decode_int(data.get("created_at", b"\x00" * 8)),
                    "profile_picture_url": picture_url,
                },
            )
        else:
            user_id = str(int(time.time() * 1_000_000))
            created_at = int(user_id)
            user_key = create_row_key("user", user_id)
            email_key = f"user_email#{google_email}".encode()
            write_row(
                TABLE_USERS,
                user_key,
                {
                    "email": google_email,
                    "password_hash": "GOOGLE_OAUTH_NO_PASSWORD",
                    "created_at": created_at,
                    "profile_picture_url": picture_url,
                },
            )
            write_row(TABLE_USERS, email_key, {"user_id": user_id})
            write_row(
                TABLE_ACCOUNTS,
                create_row_key("account", user_id),
                {"user_id": user_id, "balance": 0.0, "currency": "USD", "version": 0},
            )
            uid = user_id
            send_welcome_email(google_email)

        return self._issue_tokens(uid)

    def refresh(self, refresh_token: str) -> TokenPairResult:
        payload = _decode_refresh(refresh_token)
        user_id = payload["sub"]
        jti = payload.get("jti")
        if not jti:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

        stored = self._store.get(f"rt:{jti}")
        if not stored or stored != _sha256(refresh_token):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "Refresh token revoked or expired"
            )

        self._check_version(payload)
        self._store.delete(f"rt:{jti}")
        return self._issue_tokens(user_id)

    def logout(self, refresh_token: str) -> None:
        payload = _decode_refresh(refresh_token)
        jti = payload.get("jti")
        if jti:
            self._store.delete(f"rt:{jti}")

    def get_current_user(self, access_token: str) -> AuthUser:
        payload = _decode_access(access_token)
        self._check_version(payload)
        uid = payload["sub"]
        data = self._user_by_id(uid)
        if not data:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        return _data_to_auth_user(uid, data)

    def change_password(
        self, access_token: str, current_password: str, new_password: str
    ) -> None:
        payload = _decode_access(access_token)
        self._check_version(payload)
        uid = payload["sub"]
        data = self._user_by_id(uid)
        if not data:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        if not pwd_context.verify(
            current_password, decode_string(data.get("password_hash", b""))
        ):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect password")
        _validate_password(new_password)
        email = decode_string(data.get("email", b""))
        user_key = create_row_key("user", uid)
        write_row(
            TABLE_USERS,
            user_key,
            {
                "email": email,
                "password_hash": pwd_context.hash(new_password),
                "created_at": decode_int(data.get("created_at", b"\x00" * 8)),
            },
        )
        self._store.incr(f"uv:{uid}")
        send_password_reset_confirmation_email(email)

    def set_password(self, access_token: str, new_password: str) -> None:
        payload = _decode_access(access_token)
        self._check_version(payload)
        uid = payload["sub"]
        data = self._user_by_id(uid)
        if not data:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        current_hash = decode_string(data.get("password_hash", b""))
        if current_hash != "GOOGLE_OAUTH_NO_PASSWORD":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Password already set, use change-password instead",
            )
        _validate_password(new_password)
        user_key = create_row_key("user", uid)
        write_row(
            TABLE_USERS,
            user_key,
            {
                "email": decode_string(data.get("email", b"")),
                "password_hash": pwd_context.hash(new_password),
                "created_at": decode_int(data.get("created_at", b"\x00" * 8)),
            },
        )

    def forgot_password(self, email: str) -> None:
        result = self._user_by_email(_norm(email))
        if not result:
            print(
                f"[RESET DEBUG] Forgot password requested for unknown email: {_norm(email)}"
            )
            return
        uid, _ = result
        raw_token = secrets.token_hex(8)
        token_hash = _sha256(raw_token)
        ttl = RESET_TTL_MINUTES * 60
        self._store.setex(f"pr:{token_hash}", ttl, uid)
        send_password_reset_email(_norm(email), raw_token)

    def reset_password(self, token: str, new_password: str) -> None:
        token_hash = _sha256(token)
        uid = self._store.get(f"pr:{token_hash}")
        if not uid:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Invalid or expired reset token"
            )
        data = self._user_by_id(uid)
        if not data:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid reset token")
        _validate_password(new_password)
        email = decode_string(data.get("email", b""))
        user_key = create_row_key("user", uid)
        write_row(
            TABLE_USERS,
            user_key,
            {
                "email": email,
                "password_hash": pwd_context.hash(new_password),
                "created_at": decode_int(data.get("created_at", b"\x00" * 8)),
            },
        )
        self._store.delete(f"pr:{token_hash}")
        self._store.incr(f"uv:{uid}")
        send_password_reset_confirmation_email(email)

    def delete_user(self, access_token: str) -> None:
        payload = _decode_access(access_token)
        self._check_version(payload)
        uid = payload["sub"]
        data = self._user_by_id(uid)
        if not data:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
        email = decode_string(data.get("email", b""))
        user_key = create_row_key("user", uid)
        email_key = f"user_email#{email}".encode()
        delete_row(TABLE_USERS, user_key)
        delete_row(TABLE_USERS, email_key)
        send_user_deleted_email(email)

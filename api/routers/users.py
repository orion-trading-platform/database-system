"""Users API endpoints (Bigtable)."""

import hashlib
import time
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from database.bigtable import (
    TABLE_USERS,
    create_row_key,
    decode_int,
    decode_string,
    read_row,
    write_row,
)
from models.schemas import UserCreate, UserRead

router = APIRouter(prefix="/users", tags=["Users"])


def hash_password(password: str) -> str:
    """Hash a password using SHA-256. In production, use bcrypt or argon2."""
    return hashlib.sha256(password.encode()).hexdigest()


def _data_to_user(user_id: int, data: dict) -> UserRead:
    created_at_us = decode_int(data.get("created_at", b"\x00" * 8))
    return UserRead(
        user_id=user_id,
        email=decode_string(data.get("email", b"")),
        created_at=datetime.fromtimestamp(created_at_us / 1_000_000, tz=UTC),
    )


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user",
    description="Create a new user account with email and password. Used by the Auth service.",
)
async def create_user(user_data: UserCreate) -> UserRead:
    """Create a new user account."""
    # Check if email already exists via index row
    email_key = f"user_email#{user_data.email}".encode()
    if read_row(TABLE_USERS, email_key):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    user_id = int(time.time() * 1_000_000)
    created_at = user_id  # reuse same microsecond timestamp as created_at

    # Write primary row: user#{user_id:020d}
    user_key = create_row_key("user", user_id)
    write_row(
        TABLE_USERS,
        user_key,
        {
            "email": user_data.email,
            "password_hash": hash_password(user_data.password),
            "created_at": created_at,
        },
    )

    # Write email index row for lookup by email
    write_row(TABLE_USERS, email_key, {"user_id": user_id})

    return UserRead(
        user_id=user_id,
        email=user_data.email,
        created_at=datetime.fromtimestamp(created_at / 1_000_000, tz=UTC),
    )


@router.get(
    "/{user_id}",
    response_model=UserRead,
    summary="Get user by ID",
    description="Retrieve a user by their unique ID or email address.",
)
async def get_user(user_id: str) -> UserRead:
    """Get a user by ID or email."""
    try:
        uid = int(user_id)
        user_key = create_row_key("user", uid)
        data = read_row(TABLE_USERS, user_key)
    except ValueError:
        # Treat as email - lookup via index row
        email_key = f"user_email#{user_id}".encode()
        index_data = read_row(TABLE_USERS, email_key)
        if not index_data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        uid = decode_int(index_data.get("user_id", b"\x00" * 8))
        user_key = create_row_key("user", uid)
        data = read_row(TABLE_USERS, user_key)

    if not data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    return _data_to_user(uid, data)

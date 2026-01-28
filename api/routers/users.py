"""Users API endpoints."""

import hashlib

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.database.cloudsql import get_db
from api.models.schemas import UserCreate, UserRead
from api.models.sql_models import User

router = APIRouter(prefix="/users", tags=["Users"])


def hash_password(password: str) -> str:
    """Hash a password using SHA-256. In production, use bcrypt or argon2."""
    return hashlib.sha256(password.encode()).hexdigest()


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user",
    description="Create a new user account with email and password. Used by the Auth service.",
)
async def create_user(user_data: UserCreate, db: Session = Depends(get_db)) -> User:
    """Create a new user account."""
    # Check if email already exists
    existing = db.query(User).filter(User.email == user_data.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # Create new user
    user = User(
        email=user_data.email,
        password_hash=hash_password(user_data.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return user


@router.get(
    "/{user_id}",
    response_model=UserRead,
    summary="Get user by ID",
    description="Retrieve a user by their unique ID or email address.",
)
async def get_user(user_id: str, db: Session = Depends(get_db)) -> User:
    """Get a user by ID or email."""
    # Try to parse as integer (user_id)
    try:
        uid = int(user_id)
        user = db.query(User).filter(User.user_id == uid).first()
    except ValueError:
        # Treat as email
        user = db.query(User).filter(User.email == user_id).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    return user

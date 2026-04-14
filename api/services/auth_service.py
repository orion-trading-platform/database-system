"""Abstract auth service interface.

All auth implementations (Supabase, custom, etc.) must implement this
interface. The router delegates to whichever concrete service is active,
so the frontend API contract stays identical regardless of backend.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class AuthUser:
    """Canonical user representation returned by every auth service."""

    user_id: str
    email: str
    created_at: str  # ISO-8601 string for easy serialisation
    has_password: bool = True
    profile_picture_url: str | None = None


@dataclass
class TokenPairResult:
    """Returned after successful login / token refresh."""

    access_token: str
    refresh_token: str


class AuthService(ABC):
    """Backend-agnostic authentication contract."""

    # ---- account lifecycle ----

    @abstractmethod
    def register(self, email: str, password: str) -> AuthUser:
        """Create a new user. Raises on duplicate email."""
        ...

    @abstractmethod
    def login(self, email: str, password: str) -> TokenPairResult:
        """Validate credentials and return a token pair."""
        ...

    @abstractmethod
    def login_with_google(self, google_access_token: str) -> TokenPairResult:
        """Exchange a Google OAuth access token for our token pair."""
        ...

    # ---- token operations ----

    @abstractmethod
    def refresh(self, refresh_token: str) -> TokenPairResult:
        """Rotate a refresh token and return a new token pair."""
        ...

    @abstractmethod
    def logout(self, refresh_token: str) -> None:
        """Revoke the given refresh token."""
        ...

    # ---- user queries ----

    @abstractmethod
    def get_current_user(self, access_token: str) -> AuthUser:
        """Decode an access token and return the associated user."""
        ...

    # ---- password management ----

    @abstractmethod
    def change_password(
        self, access_token: str, current_password: str, new_password: str
    ) -> None:
        ...

    @abstractmethod
    def set_password(self, access_token: str, new_password: str) -> None:
        """Set initial password for a Google OAuth user (no existing password)."""
        ...

    @abstractmethod
    def forgot_password(self, email: str) -> None:
        """Initiate the reset flow (send email). Must not reveal whether the email exists."""
        ...

    @abstractmethod
    def reset_password(self, token: str, new_password: str) -> None:
        """Complete the reset flow."""
        ...

    @abstractmethod
    def delete_user(self, access_token: str) -> None:
        """Delete the authenticated user's account permanently."""
        ...

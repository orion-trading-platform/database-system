"""Centralized email service using Resend API."""

from __future__ import annotations

import resend
from config import settings

# ---- config ----
RESEND_API_KEY = settings.resend_api_key
FROM_EMAIL = settings.from_email
RESET_PASSWORD_URL = settings.reset_password_url
RESET_TTL_MINUTES = settings.reset_token_expire_minutes


# ---- templates ----

def _password_reset_html(reset_url: str) -> str:
    return f"""
    <h1>Password Reset Request</h1>
    <p>Click the link below to reset your password.
       This link expires in {RESET_TTL_MINUTES} minutes.</p>
    <p><a href="{reset_url}">Reset Password</a></p>
    <p>If you didn't request this, please ignore this email.</p>
    """


# ---- public API ----

def send_password_reset_email(email: str, token: str) -> None:
    """Send a password-reset email via Resend.

    Falls back to printing the token if RESEND_API_KEY is not configured.
    """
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
                "html": _password_reset_html(reset_url),
            }
        )
        print(f"[RESET EMAIL] Successfully sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] {e}")

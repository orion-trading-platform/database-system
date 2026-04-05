"""Centralized email service using Resend API."""

from __future__ import annotations

import resend
from config import settings

# ---- config ----
RESEND_API_KEY = settings.resend_api_key
FROM_EMAIL = settings.from_email
RESET_TTL_MINUTES = settings.reset_token_expire_minutes


# ---- templates ----

def _password_reset_html(token: str) -> str:
    return f"""
    <h1>Password Reset Request</h1>
    <p>Enter the code below to reset your password.
       This code expires in {RESET_TTL_MINUTES} minutes.</p>
    <p style="font-size:1.4em;letter-spacing:0.1em;font-family:monospace;"><strong>{token}</strong></p>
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
    try:
        resend.Emails.send(
            {
                "from": FROM_EMAIL,
                "to": [email],
                "subject": "Reset Your Password",
                "html": _password_reset_html(token),
            }
        )
        print(f"[RESET EMAIL] Successfully sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] {e}")

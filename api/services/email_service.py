"""Centralized email service using Resend API."""

from __future__ import annotations

from pathlib import Path

import resend
from config import settings

# ---- config ----
RESEND_API_KEY = settings.resend_api_key
FROM_EMAIL = settings.from_email
RESET_TTL_MINUTES = settings.reset_token_expire_minutes

_EMAILS_DIR = Path(__file__).parent.parent / "emails"


# ---- templates ----

def _load_template(name: str, **replacements: str) -> str:
    html = (_EMAILS_DIR / f"{name}.html").read_text()
    for key, val in replacements.items():
        html = html.replace(f"{{{{{key}}}}}", val)
    return html


# ---- public API ----

def send_password_reset_email(email: str, token: str) -> None:
    """Send a password_reset email via Resend.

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
                "html": _load_template("password_reset", reset_token=token, expire_minutes=str(RESET_TTL_MINUTES)),
            }
        )
        print(f"[RESET EMAIL] Successfully sent to {email}")
    except Exception as e:
        print(f"[RESET EMAIL ERROR] {e}")

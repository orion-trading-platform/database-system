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
    html = (_EMAILS_DIR / f"{name}.html").read_text(encoding="utf-8")
    for key, val in replacements.items():
        html = html.replace(f"{{{{{key}}}}}", val)
    return html


def _user_name(email: str) -> str:
    return email.split("@")[0]


def _send(email: str, subject: str, html: str) -> None:
    resend.api_key = RESEND_API_KEY
    try:
        resend.Emails.send(
            {"from": FROM_EMAIL, "to": [email], "subject": subject, "html": html}
        )
        print(f"[EMAIL] '{subject}' sent to {email}")
    except Exception as e:
        print(f"[EMAIL ERROR] '{subject}' to {email}: {e}")


# ---- public API ----


def send_password_reset_email(email: str, token: str) -> None:
    if not RESEND_API_KEY:
        print(f"[RESET EMAIL to {email}] RESEND_API_KEY not configured, skipping")
        print(f"[RESET TOKEN] {token}")
        return
    html = _load_template(
        "password_reset",
        reset_token=token,
        expire_minutes=str(RESET_TTL_MINUTES),
        user_name=_user_name(email),
    )
    _send(email, "Reset Your Password", html)


def send_welcome_email(email: str) -> None:
    if not RESEND_API_KEY:
        print(f"[WELCOME EMAIL to {email}] RESEND_API_KEY not configured, skipping")
        return
    _send(
        email,
        "Welcome to Orion",
        _load_template("welcome_upon_signup", user_name=_user_name(email)),
    )


def send_password_reset_confirmation_email(email: str) -> None:
    if not RESEND_API_KEY:
        print(
            f"[PASSWORD CHANGED EMAIL to {email}] RESEND_API_KEY not configured, skipping"
        )
        return
    _send(
        email,
        "Your Password Was Changed",
        _load_template("password_reset_confirmation", user_name=_user_name(email)),
    )


def send_user_deleted_email(email: str) -> None:
    if not RESEND_API_KEY:
        print(
            f"[ACCOUNT DELETED EMAIL to {email}] RESEND_API_KEY not configured, skipping"
        )
        return
    _send(
        email,
        "Your Orion Account Has Been Deleted",
        _load_template("user_deleted", user_name=_user_name(email)),
    )

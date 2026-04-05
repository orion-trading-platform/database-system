"""reCAPTCHA v2 verification via Google's siteverify API."""

import requests
from config import settings


def verify_recaptcha(token: str) -> bool:
    """Verify a reCAPTCHA v2 token with Google.

    Returns True immediately if RECAPTCHA_SECRET_KEY is not configured (local dev bypass).
    """
    if not settings.recaptcha_secret_key:
        return True
    resp = requests.post(
        "https://www.google.com/recaptcha/api/siteverify",
        data={"secret": settings.recaptcha_secret_key, "response": token},
        timeout=5,
    )
    return resp.json().get("success", False)

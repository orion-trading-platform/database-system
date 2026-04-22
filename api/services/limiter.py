from slowapi import Limiter
from fastapi import Request


def get_real_ip(request: Request) -> str:
    """Extract real client IP from headers, falling back to the connection IP."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # X-Forwarded-For can be a comma-separated list. The first IP is the client.
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


# Use our custom IP extractor
limiter = Limiter(key_func=get_real_ip, headers_enabled=True)

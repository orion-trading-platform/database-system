"""Configuration settings for the Trading Platform API."""

from pydantic import ConfigDict, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = ConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # Local Development Mode
    use_local_db: bool = False  # Set to False in production

    # Cloud SQL Configuration
    cloudsql_instance_connection_name: str = ""
    cloudsql_database: str = "trading_platform"
    cloudsql_user: str = "postgres"
    cloudsql_password: str = ""

    # Bigtable Configuration
    bigtable_project_id: str = ""
    bigtable_instance_id: str = ""

    # API Configuration
    api_title: str = "Trading Platform API"
    api_version: str = "0.1.0"
    debug: bool = False

    # Redis Configuration
    redis_url: str = "redis://localhost:6379/0"
    use_redis: bool | None = None
    # Authentication Configuration
    # Separate keys for access and refresh tokens (defaults for local/dev)
    access_secret_key: str = "CHANGE_ME_ACCESS_SECRET"
    refresh_secret_key: str = "CHANGE_ME_REFRESH_SECRET"

    # Token lifetimes
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    reset_token_expire_minutes: int = 30

    # Email / reset config
    resend_api_key: str | None = None
    reset_password_url: str = "http://localhost:3000/reset-password"
    from_email: str = "noreply@example.com"

    # Backwards-compatible single JWT secret (optional)
    jwt_secret_key: str | None = None

    # Auth provider: "supabase" (default) or "custom" (self-hosted JWT + Argon2)
    auth_provider: str = "supabase"

    # Supabase Configuration (required when auth_provider = "supabase")
    supabase_url: str = ""
    # The "service_role" key from Supabase Dashboard > Settings > API Keys
    # (under "Legacy anon, service_role API keys" tab)
    # Required for admin operations (list users, update passwords, etc.)
    # The newer "Secret key" does NOT have sufficient admin permissions.
    supabase_service_role_key: str = ""

    @model_validator(mode="after")
    def validate_secrets(self) -> "Settings":
        """Ensure JWT secrets are not left at default placeholder values.
        
        Prevents accidental deployment with insecure default secrets.
        Raises ValueError if secrets contain 'CHANGE_ME' placeholder.
        """
        if "CHANGE_ME" in self.access_secret_key:
            raise ValueError(
                "ACCESS_SECRET_KEY contains placeholder 'CHANGE_ME'. "
                "Generate a secure 32-byte hex secret:\n"
                "  python -c \"import secrets; print(secrets.token_hex(32))\"\n"
                "Then set ACCESS_SECRET_KEY in your .env file."
            )
        if "CHANGE_ME" in self.refresh_secret_key:
            raise ValueError(
                "REFRESH_SECRET_KEY contains placeholder 'CHANGE_ME'. "
                "Generate a secure 32-byte hex secret:\n"
                "  python -c \"import secrets; print(secrets.token_hex(32))\"\n"
                "Then set REFRESH_SECRET_KEY in your .env file."
            )
        return self


settings = Settings()

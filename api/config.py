"""Configuration settings for the Trading Platform API."""

from pydantic import ConfigDict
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


settings = Settings()

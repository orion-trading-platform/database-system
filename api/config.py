"""Configuration settings for the Trading Platform API."""

from pydantic import ConfigDict
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = ConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local mode: in-memory Bigtable mock. Set USE_LOCAL_DB=false for real GCP Bigtable.
    use_local_db: bool = True

    # Bigtable Configuration
    bigtable_project_id: str = ""
    bigtable_instance_id: str = ""

    # API Configuration
    api_title: str = "Trading Platform API"
    api_version: str = "0.1.0"
    debug: bool = False


settings = Settings()

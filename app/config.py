from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded strictly from environment variables (or local .env)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "boston-data-validator"
    app_env: str = "local"
    app_version: str = "0.1.0"
    log_level: str = "INFO"

    # In Azure Container Apps this value is injected from Azure Key Vault via secretRef.
    validation_api_key: str = ""
    require_api_key: bool = True

    max_batch_size: int = 500


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()

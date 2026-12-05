from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Every value comes from an environment variable."""

    model_config = SettingsConfigDict(env_prefix="CAL_", env_file=None, extra="ignore")

    database_url: str = "sqlite+pysqlite:///./calibration.db"
    app_env: str = "dev"
    shadow_days_required: int = 14
    audit_sink: str = "s2-audit-mock"
    notification_channel: str = "inbox"
    default_page_size: int = 20
    max_page_size: int = 100


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
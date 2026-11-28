"""Application settings (pydantic-settings, env prefix ``RG_``, optional ``.env``)."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RealityGap AI"
    app_version: str = "0.1.0"
    environment: str = "local"
    log_level: str = "INFO"

    database_url: str = "sqlite:///./realitygap.db"
    # Defaults to <repo>/storage (contains snapshots/ and uploads/); override with RG_STORAGE_DIR.
    storage_dir: Path = _REPO_ROOT / "storage"

    max_upload_bytes: int = 20 * 1024 * 1024
    max_sources_per_investigation: int = 5
    # Request-body caps, enforced before the body is read/spooled (Content-Length and streaming).
    # PDF upload route: max_upload_bytes * max_sources_per_investigation + upload_overhead_bytes.
    upload_overhead_bytes: int = 64 * 1024
    # Every other route (JSON bodies).
    max_request_bytes: int = 1024 * 1024

    dev_auth_enabled: bool = True
    dev_user_email: str = "local@localhost"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Worker behaviour (consumed by app.workers; kept here so there is one settings object).
    job_max_attempts: int = 3
    job_stale_after_seconds: int = 600


settings = Settings()

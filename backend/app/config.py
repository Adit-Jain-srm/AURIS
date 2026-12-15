"""Runtime configuration, read from AURIS_* environment variables (and .env files)."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AURIS_",
        # Repo-root .env first, then backend/.env; later files win.
        env_file=("../.env", ".env"),
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"

    # SQLite works out of the box for quick local runs and unit tests.
    # Docker Compose / CI point this at PostgreSQL.
    database_url: str = "sqlite:///./var/auris.db"

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_dir: Path = Path("./var/storage")
    s3_endpoint_url: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_bucket: str = "auris"
    s3_region: str = "us-east-1"

    max_upload_mb: int = Field(default=200, ge=1)

    # Scanned-page handling.
    # auto = PaddleOCR if installed, else RapidOCR (PaddleOCR models on ONNX), else none.
    ocr_engine: Literal["auto", "paddle", "rapidocr", "none"] = "auto"
    ocr_dpi: int = Field(default=300, ge=100, le=600)
    ocr_lang: str = "en"
    # A page with fewer readable characters than this, mostly covered by images, is "scanned".
    scanned_min_chars: int = Field(default=25, ge=0)
    scanned_min_image_coverage: float = Field(default=0.5, ge=0.0, le=1.0)
    # A page that is almost entirely one picture is scanned unless it has this much real text.
    scanned_full_page_coverage: float = Field(default=0.9, ge=0.0, le=1.0)
    scanned_full_page_max_chars: int = Field(default=200, ge=0)
    # Newspaper-sized scans are rendered smaller than ocr_dpi so no side exceeds this.
    ocr_max_side_px: int = Field(default=4500, ge=1000)

    # The time the appraisal is being prepared. Public snapshots older than the limit before it
    # are flagged as stale. Unset: no staleness check (the capture times are still recorded).
    appraisal_as_of: datetime | None = None
    snapshot_max_age_hours: int = Field(default=24, ge=1)

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()

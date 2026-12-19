"""Runtime configuration, read from AURIS_* environment variables (and .env files)."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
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
    # A credit rating older than this (before the appraisal time, or else the bid opening date)
    # is flagged: ratings are reviewed at least once a year.
    rating_max_age_days: int = Field(default=365, ge=1)
    # Exposure data is reported quarterly: older than this and it may no longer be current.
    exposure_max_age_days: int = Field(default=100, ge=1)

    # Vision-LLM fallback for fields the rule-based extractors could not read well (see
    # app/extraction/fallback.py). Off by default. "replay" answers from a recorded file and
    # sends nothing anywhere; "anthropic" sends page images to an external model and runs only
    # when vision_fallback_approved is set AND the document is synthetic or no more
    # confidential than vision_fallback_max_confidentiality. Uploads default to confidential.
    vision_fallback: Literal["none", "replay", "anthropic"] = "none"
    vision_fallback_approved: bool = False
    vision_fallback_max_confidentiality: Literal[
        "public", "internal", "confidential", "restricted"
    ] = "public"
    vision_fallback_replay_path: Path | None = None
    # The ID of the model your organisation approved for this use. No default on purpose:
    # the anthropic provider will not start until someone names one.
    vision_fallback_model: str = ""
    vision_fallback_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    # A rule-based reading with OCR confidence below this is re-read by the fallback.
    vision_fallback_min_confidence: float = Field(default=0.90, ge=0.0, le=1.0)
    vision_fallback_max_pages: int = Field(default=4, ge=0)  # pages sent per document
    # Page images are rendered to fit the model's vision limits so it never resizes them.
    vision_fallback_max_edge_px: int = Field(default=2576, ge=256)
    vision_fallback_max_image_tokens: int = Field(default=4784, ge=64)

    # AI-generated analysis in the IC Note (see app/narrative). Off by default. The model is given
    # only verified facts and fresh calculations, each with its citation, and code checks every
    # paragraph (citations, numbers, no recommendation language) before a reviewer sees it.
    # "replay" answers from a recorded file and sends nothing anywhere. "anthropic" runs only
    # when narrative_approved is set; facts from a document more confidential than
    # narrative_max_confidentiality (synthetic documents excepted) are never sent.
    narrative_provider: Literal["none", "replay", "anthropic"] = "none"
    narrative_approved: bool = False
    narrative_max_confidentiality: Literal["public", "internal", "confidential", "restricted"] = (
        "public"
    )
    narrative_replay_path: Path | None = None
    # The ID of the model your organisation approved for this use. No default on purpose.
    narrative_model: str = ""
    narrative_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"

    # Human review (Sprint 2). With interrupts on, a run pauses for a reviewer whenever it has
    # blocking missing evidence, a material conflict, stale data or an uncertain policy outcome.
    review_interrupts: bool = True
    # Where LangGraph checkpoints are kept when the database is SQLite. Unset: next to the
    # SQLite database file. (PostgreSQL deployments keep checkpoints in PostgreSQL.)
    checkpoint_path: Path | None = None
    # Staff identities are exact, lower-case account names. Only listed staff may check.
    staff_passwords: dict[str, str] = Field(default_factory=dict, repr=False)
    authorized_approvers: list[str] = []
    session_db: Path = Path("./var/sessions.db")
    guest_access: bool = True
    # Never enabled on a server that has a private team workspace.
    evaluation_only: bool = False

    @field_validator("authorized_approvers")
    @classmethod
    def normalize_approvers(cls, names: list[str]) -> list[str]:
        return [name.strip().lower() for name in names if name.strip()]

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

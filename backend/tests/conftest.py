from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.devtools.synthetic import build_synthetic_price_band_ad, build_synthetic_rhp
from app.ingestion.ocr import OcrLine, load_ocr_engine
from app.main import create_fixture_app as create_app


class FakeOcr:
    """Deterministic stand-in so most tests don't depend on a real OCR model."""

    name = "fake-ocr-1.0"

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, image: np.ndarray) -> list[OcrLine]:
        self.calls += 1
        return [
            OcrLine("PRICE BAND Rs. 100 TO Rs. 105", 0.98, (100.0, 200.0, 900.0, 260.0)),
            OcrLine("BID OPENS 12 OCTOBER 2026", 0.95, (100.0, 300.0, 800.0, 350.0)),
        ]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        local_storage_dir=tmp_path / "storage",
        ocr_dpi=150,
        # Extraction and export tests run straight through. The human-review gate (on by
        # default) is exercised in tests/test_review.py with its own settings.
        review_interrupts=False,
        _env_file=None,  # type: ignore[call-arg]
    )


@pytest.fixture
def fake_ocr() -> FakeOcr:
    return FakeOcr()


def make_client(settings: Settings, ocr_engine: object) -> Iterator[TestClient]:
    app = create_app(settings, ocr_engine=ocr_engine)  # type: ignore[arg-type]
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.services.engine)
        yield client


_client = make_client  # the name other test modules import


@pytest.fixture
def client(settings: Settings, fake_ocr: FakeOcr) -> Iterator[TestClient]:
    yield from make_client(settings, fake_ocr)


@pytest.fixture
def client_without_ocr(settings: Settings) -> Iterator[TestClient]:
    yield from make_client(settings, None)


@pytest.fixture
def client_real_ocr(settings: Settings) -> Iterator[TestClient]:
    engine = load_ocr_engine("rapidocr")
    if engine is None:
        pytest.skip("RapidOCR is not installed (pip install -e '.[ocr-lite]')")
    yield from make_client(settings, engine)


@pytest.fixture(scope="session")
def rhp_pdf() -> bytes:
    return build_synthetic_rhp()


@pytest.fixture(scope="session")
def ad_pdf() -> bytes:
    return build_synthetic_price_band_ad()

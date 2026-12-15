"""OCR engines for scanned pages.

Two interchangeable engines, both running PaddleOCR's PP-OCR models:
- "paddle":   the PaddleOCR library itself (PaddlePaddle runtime).
- "rapidocr": the same model family on ONNX Runtime; light and installable everywhere.
If neither is installed, scanned pages are marked "OCR unavailable" for review.
Nothing is ever guessed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Protocol

import numpy as np

from app.ingestion.pdf import BBox

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    bbox_px: BBox


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: np.ndarray) -> list[OcrLine]: ...


def _package_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "unknown"


def _polygon_to_bbox(points: Any) -> BBox:
    array = np.asarray(points, dtype=float).reshape(-1, 2)
    return (
        float(array[:, 0].min()),
        float(array[:, 1].min()),
        float(array[:, 0].max()),
        float(array[:, 1].max()),
    )


class RapidOcrEngine:
    def __init__(self) -> None:
        from rapidocr import RapidOCR

        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
        self._engine = RapidOCR()
        self.name = f"rapidocr-{_package_version('rapidocr')}"

    def recognize(self, image: np.ndarray) -> list[OcrLine]:
        result: Any = self._engine(image)  # rapidocr's stub types are a broad union
        if result.txts is None or result.boxes is None or result.scores is None:
            return []
        return [
            OcrLine(text=str(text), confidence=float(score), bbox_px=_polygon_to_bbox(box))
            for text, score, box in zip(result.txts, result.scores, result.boxes, strict=True)
            if str(text).strip()
        ]


class PaddleOcrEngine:
    def __init__(self, lang: str) -> None:
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(
            lang=lang,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        self.name = f"paddleocr-{_package_version('paddleocr')}"

    def recognize(self, image: np.ndarray) -> list[OcrLine]:
        lines: list[OcrLine] = []
        for result in self._ocr.predict(image):
            texts = result["rec_texts"]
            scores = result["rec_scores"]
            polygons = result["rec_polys"]
            for text, score, polygon in zip(texts, scores, polygons, strict=True):
                if str(text).strip():
                    lines.append(OcrLine(str(text), float(score), _polygon_to_bbox(polygon)))
        return lines


@lru_cache(maxsize=4)
def load_ocr_engine(choice: str, lang: str = "en") -> OcrEngine | None:
    """Return the configured engine, or None if OCR is disabled / not installed."""
    if choice == "none":
        return None
    candidates = ["paddle", "rapidocr"] if choice == "auto" else [choice]
    for candidate in candidates:
        try:
            engine: OcrEngine = PaddleOcrEngine(lang) if candidate == "paddle" else RapidOcrEngine()
        except ImportError:
            logger.info("OCR engine %s is not installed", candidate)
            continue
        except Exception:
            logger.warning("OCR engine %s failed to start", candidate, exc_info=True)
            continue
        logger.info("Using OCR engine %s", engine.name)
        return engine
    logger.warning("No OCR engine available; scanned pages will need manual review")
    return None

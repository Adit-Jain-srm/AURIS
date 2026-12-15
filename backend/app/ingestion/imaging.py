"""Page rendering, OCR pre-processing, redaction detection and evidence crops (OpenCV)."""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf

from app.config import Settings
from app.ingestion.pdf import BBox

# Dark pixels darker than this count as "ink" for redaction detection.
_REDACTION_DARK_LEVEL = 50
# A redaction box must cover at least this share of the page ...
_REDACTION_MIN_AREA_FRACTION = 0.001
# ... and be this solidly filled (text glyphs and table lines are far emptier).
_REDACTION_MIN_FILL = 0.9


def ocr_render_dpi(page: pymupdf.Page, settings: Settings) -> int:
    """Resolution to render a scanned page at: `ocr_dpi`, lowered for very large pages.

    A newspaper page is ~33 inches tall; at 300 dpi that is a 60-megapixel image that adds
    nothing (the scan itself is far smaller), so the longest side is capped.
    """
    longest_inches = max(page.rect.width, page.rect.height) / 72.0
    return max(72, min(settings.ocr_dpi, int(settings.ocr_max_side_px / longest_inches)))


def render_page_rgb(page: pymupdf.Page, dpi: int) -> np.ndarray:
    """Render a page (rotation applied) to an RGB uint8 array."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return array.copy()


def encode_png(rgb: np.ndarray) -> bytes:
    ok, buffer = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return bytes(buffer.tobytes())


def to_gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def preprocess_for_ocr(rgb: np.ndarray) -> np.ndarray:
    """Clean a scan for OCR without changing its geometry (so boxes map back 1:1).

    Grey-scale, light denoise and local contrast boost. Returned as 3-channel BGR,
    which both OCR engines accept.
    """
    gray = to_gray(rgb)
    gray = cv2.medianBlur(gray, 3)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def detect_redactions(gray: np.ndarray) -> list[BBox]:
    """Find solid dark rectangles (black-box redactions). Returns pixel boxes."""
    height, width = gray.shape[:2]
    min_area = _REDACTION_MIN_AREA_FRACTION * width * height
    _, mask = cv2.threshold(gray, _REDACTION_DARK_LEVEL, 255, cv2.THRESH_BINARY_INV)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[BBox] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = w * h
        if area < min_area or w < 20 or h < 8:
            continue
        fill = cv2.countNonZero(mask[y : y + h, x : x + w]) / area
        if fill >= _REDACTION_MIN_FILL:
            boxes.append((float(x), float(y), float(x + w), float(y + h)))
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def px_to_pt(bbox: BBox, dpi: int) -> BBox:
    scale = 72.0 / dpi
    x0, y0, x1, y1 = bbox
    return (round(x0 * scale, 2), round(y0 * scale, 2), round(x1 * scale, 2), round(y1 * scale, 2))


def crop_png(rgb: np.ndarray, bbox_pt: BBox, dpi: int, pad_pt: float = 4.0) -> bytes:
    """Crop a region (PDF points) out of a page image rendered at `dpi`."""
    scale = dpi / 72.0
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = bbox_pt
    left = max(int((x0 - pad_pt) * scale), 0)
    top = max(int((y0 - pad_pt) * scale), 0)
    right = min(int((x1 + pad_pt) * scale) + 1, width)
    bottom = min(int((y1 + pad_pt) * scale) + 1, height)
    if right <= left or bottom <= top:
        raise ValueError(f"empty crop for bbox {bbox_pt}")
    return encode_png(rgb[top:bottom, left:right])

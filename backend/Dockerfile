FROM python:3.12-slim

# ocr-lite = PaddleOCR models on ONNX Runtime (small, fast to build).
# ocr      = full PaddleOCR + PaddlePaddle (large).
ARG OCR_EXTRA=ocr-lite

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv
COPY pyproject.toml ./
COPY app ./app
RUN pip install ".[${OCR_EXTRA}]"

# Load the OCR engine once while building, so its model files are in the image
# (if the library fetches them on first use, that happens here, not at run time).
RUN if [ "$OCR_EXTRA" = "ocr-lite" ]; then python -c "from rapidocr import RapidOCR; RapidOCR()"; fi

COPY alembic.ini ./
COPY alembic ./alembic

RUN useradd --system --create-home --uid 10001 auris \
    && mkdir -p /data/storage /data/auth \
    && chown -R auris /data
USER auris

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/health', timeout=4)"

# Apply database migrations, then start the API.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]

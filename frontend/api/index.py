"""Vercel entry point. Only the synthetic app may run on this deployment."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_server"))

from app.web import evaluation_app  # noqa: E402

app = evaluation_app(hosted=True)

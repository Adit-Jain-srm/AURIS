"""Open a throwaway copy of one synthetic appraisal, isolated from staff services."""

from __future__ import annotations

import base64
import gzip
import hashlib
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

from fastapi import Request

from app.config import Settings
from app.db import make_engine, make_session_factory, upgrade_database
from app.services import Services
from app.session_store import SessionStore
from app.storage import LocalObjectStore, original_key

DATA = Path(__file__).with_name("scenarios")


@contextmanager
def exercise(
    request: Request,
    store: SessionStore,
    key: str,
    revision: str,
    snapshot: str,
    actor: str,
    reviewer: bool,
) -> Iterator[None]:
    """No user-supplied DB paths, live extraction, external models or release keys."""
    role = "reviewer" if reviewer else "analyst"
    packed = base64.b64decode(snapshot) if snapshot else (DATA / f"{role}.sqlite.gz").read_bytes()
    with tempfile.TemporaryDirectory(prefix="auris-") as tmp:
        root = Path(tmp)
        db = root / "run.db"
        db.write_bytes(gzip.decompress(packed))
        settings = Settings(
            _env_file=None,
            database_url=f"sqlite:///{db.as_posix()}",
            local_storage_dir=root,
            storage_backend="local",
            ocr_engine="none",
            narrative_provider="none",
            vision_fallback="none",
            evaluation_only=True,
            authorized_approvers=[actor] if reviewer else [],
        )
        upgrade_database(settings.database_url)
        engine = make_engine(settings.database_url)
        files = LocalObjectStore(root)
        if request.scope["endpoint"].__name__ in {
            "page_image",
            "evidence_crop",
            "download_original",
        }:
            with ZipFile(DATA / "documents.zip") as documents:
                for filename in documents.namelist():
                    contents = documents.read(filename)
                    files.put(
                        original_key(hashlib.sha256(contents).hexdigest(), Path(filename).suffix),
                        contents,
                        "",
                    )
        services = Services(settings, engine, make_session_factory(engine), files, None)
        request.state.workspace = services
        try:
            yield
        finally:
            services.close()
        if request.method == "POST":
            payload = base64.b64encode(gzip.compress(db.read_bytes(), compresslevel=2)).decode()
            store.save(key, revision, payload)

"""Freeze the verified synthetic rehearsal for the public site. No live server or credentials."""

import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import quote

from fastapi.testclient import TestClient

from app.devtools.packet import DOCUMENTS


def snapshot(client: TestClient, verified: Path, frontend: Path) -> None:
    """Export only the workbench reads for the disposable, single-run MVP database."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "demo"

        def write(path: str, value: bytes) -> None:
            target = root / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value)

        def read(path: str) -> Any:
            data = client.get("/api" + path).raise_for_status().json()
            route, _, query = path.partition("?")
            # Only canonical fields are requested. Lineage also has one view per focus node.
            if query.startswith("node="):
                route += "/" + re.sub(r"[^a-zA-Z0-9_-]", "_", query[5:])
            write(route + ".json", json.dumps(data, separators=(",", ":")).encode())
            return data

        sources = {d.filename: d.build() for d in DOCUMENTS}
        docs = read("/documents")
        runs = read("/runs")
        if (
            len(runs) != 1
            or runs[0]["id"] != verified.name
            or runs[0]["status"] != "completed"
            or len(docs) != len(sources)
            or {d["filename"] for d in docs} != set(sources)
            or not all(d["is_synthetic"] and not d["owner"] for d in docs)
        ):
            raise ValueError("Expected exactly the verified synthetic packet and one draft")

        read("/stats")
        read("/catalog/fields")
        for doc in docs:
            name = doc["filename"]
            if hashlib.sha256(sources[name]).hexdigest() != doc["sha256"]:
                raise ValueError("Input differs from the generated synthetic fixture")
            write("/originals/" + name, sources[name])
            base = "/documents/" + doc["id"]
            for page in read(base)["pages"]:
                route = f"{base}/pages/{page['page_number']}"
                pdf = doc["content_type"] == "application/pdf"
                if pdf:
                    image = client.get("/api" + route + "/image?dpi=130").raise_for_status()
                    write(route + ".png", image.content)
                for item in read(route)["evidence"]:
                    evidence = "/evidence/" + item["id"]
                    write(evidence + ".json", json.dumps(item).encode())
                    if pdf:
                        crop = client.get("/api" + evidence + "/crop").raise_for_status()
                        write(evidence + ".png", crop.content)

        run = "/runs/" + verified.name
        for suffix in ("", "/metrics", "/exceptions", "/coverage", "/checkpoint", "/signoff"):
            read(run + suffix)
        for field in read(run + "/fields?role=canonical&limit=5000"):
            read("/fields/" + field["id"])
        for item in read(run + "/review/queue")["items"]:
            read(run + "/review/exceptions/" + item["exception"]["id"])
        for node in read(run + "/lineage")["nodes"]:
            if node["type"] in {"metric", "policy", "section"}:
                read(run + "/lineage?node=" + quote(node["id"], safe=""))

        # The public downloads and the workbench must refer to the same audited run.
        bundle = Path(tmp) / "demo.tar.gz"
        with tarfile.open(bundle, "w:gz") as archive:
            archive.add(root, arcname="demo")
        shutil.copyfile(bundle, frontend / bundle.name)
        for name in ("audit.zip", "ic-note.docx", "ipo-working.xlsx", "exceptions-compliance.xlsx"):
            shutil.copyfile(verified / name, frontend / "public/examples" / name)

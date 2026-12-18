"""Keep the static workbench, public downloads and verified synthetic packet together."""

import hashlib
import json
import tarfile
from pathlib import Path, PurePosixPath

from app.devtools.mvp import PACKET, REPORTS, verify_package
from app.devtools.packet import DOCUMENTS


def test_public_workbench_matches_the_synthetic_draft():
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    examples = frontend / "public/examples"
    with tarfile.open(frontend / "demo.tar.gz") as archive:
        files = {}
        for entry in archive:
            path = PurePosixPath(entry.name)
            assert path.is_relative_to("demo") and ".." not in path.parts
            assert entry.isdir() or entry.isfile()
            if entry.isfile():
                assert entry.name not in files
                files[entry.name] = archive.extractfile(entry).read()

    docs = json.loads(files["demo/documents.json"])
    (run,) = json.loads(files["demo/runs.json"])
    assert run["status"] == "completed"
    assert set(run["document_ids"]) == {d["id"] for d in docs}
    assert len(docs) == len(DOCUMENTS) and all(d["is_synthetic"] for d in docs)
    hashes = {}
    for fixture in DOCUMENTS:
        data = (PACKET / "documents" / fixture.filename).read_bytes()
        assert files["demo/originals/" + fixture.filename] == data
        hashes[fixture.filename] = hashlib.sha256(data).hexdigest()
    assert {d["filename"]: d["sha256"] for d in docs} == hashes
    assert (examples / "price-band.pdf").read_bytes() == files["demo/originals/price_band_ad.pdf"]
    reports, manifest = verify_package((examples / "audit.zip").read_bytes(), run["id"], hashes)
    assert {d["id"] for d in manifest} == set(run["document_ids"])
    for name in REPORTS:
        assert (examples / name).read_bytes() == reports[name]

    for doc in docs:
        base = "demo/documents/" + doc["id"]
        for page in json.loads(files[base + ".json"])["pages"]:
            key = f"{base}/pages/{page['page_number']}"
            if doc["content_type"] == "application/pdf":
                assert key + ".png" in files
            for evidence in json.loads(files[key + ".json"])["evidence"]:
                assert evidence["document_sha256"] == doc["sha256"]
                if doc["content_type"] == "application/pdf":
                    assert "demo/evidence/" + evidence["id"] + ".png" in files

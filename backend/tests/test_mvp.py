"""Negative controls for the synthetic submission rehearsal."""

import hashlib
import io
import json
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from app.devtools.mvp import EXPECTED, MEMBERS, verify_excel, verify_package


@pytest.mark.parametrize("failure", ["draft", "source", "checksum", "unexpected", "missing"])
def test_demo_rejects_unsafe_or_damaged_archives(failure):
    payload = b"example"
    entry = {"size_bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
    manifest = {
        "run_id": "demo",
        "run_status": "completed",
        "draft": failure != "draft",
        "synthetic": True,
        "documents": [
            {"filename": "test.pdf", "sha256": "123", "is_synthetic": failure != "source"},
        ],
        "outputs": dict.fromkeys(MEMBERS, entry),
    }
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name in MEMBERS:
            if failure == "missing" and name == "ic-note.docx":
                continue
            archive.writestr(name, b"changed" if failure == "checksum" else payload)
        if failure == "unexpected":
            archive.writestr("../other", payload)
    with pytest.raises(ValueError):
        verify_package(stream.getvalue(), "demo", {"test.pdf": "123"})


def test_expected_constants_are_not_spreadsheet_calculations(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Financials"
    for key, value in EXPECTED.items():
        ws.append([key, float(value), float(value), 0])
    path = tmp_path / "hardcoded.xlsx"
    wb.save(path)
    with pytest.raises(ValueError, match="spreadsheet check"):
        verify_excel(path)

"""Count how full each of the sample IC Note's 22 sections is for the latest nine-document run.

Prints counts only, never note text, so it is safe to run against confidential documents.
Run inside the backend container:

    docker exec -i <backend> python -m app.devtools.ic_completeness
"""

import io
import json

from docx import Document
from sqlalchemy import select

from app.config import get_settings
from app.db import make_engine, make_session_factory
from app.exports import templates as tpl
from app.exports.data import load_export
from app.exports.ic_note import build_ic_note
from app.models import Run

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_HEADINGS = [h.lower() for h in tpl.NOTE_HEADINGS]


def _starts_section(text: str, style: str) -> bool:
    return style.startswith("Heading") or any(text.lower().startswith(h) for h in _HEADINGS)


def _kind(text: str) -> str | None:
    """filled, missing (no source value), human (left blank for a person) or None (a citation)."""
    if tpl.UNAVAILABLE in text:
        return "missing"
    if "____" in text or "analyst to complete" in text.lower():
        return "human"
    if text.lower().startswith(("source:", "sources:")):
        return None
    return "filled"


def count(note: bytes) -> dict[str, dict[str, int]]:
    sections: dict[str, dict[str, int]] = {}
    current: str | None = None
    for child in Document(io.BytesIO(note)).element.body.iterchildren():
        tag = child.tag.split("}")[1]
        if tag == "p":
            style = child.xpath("string(.//w:pStyle/@w:val)")
            text = "".join(child.itertext()).strip()
            if text and _starts_section(text, style):
                current = text
                sections.setdefault(current, {"filled": 0, "missing": 0, "human": 0})
                if "____" in text:
                    sections[current]["human"] += 1
                continue
            kind = _kind(text) if text else None
            if current and kind:
                sections[current][kind] += 1
        elif tag == "tbl" and current:
            for row in child.iter(f"{_W}tr"):
                cells = ["".join(cell.itertext()).strip() for cell in row.iter(f"{_W}tc")]
                for cell in cells[1:]:  # the first cell is the row label
                    kind = _kind(cell) if cell else "human"
                    if kind:
                        sections[current][kind] += 1
    return sections


def main() -> None:
    factory = make_session_factory(make_engine(get_settings().database_url))
    with factory() as session:
        runs = session.scalars(select(Run).order_by(Run.created_at.desc())).all()
        run = next(r for r in runs if len(r.document_ids) >= 9)
        data = load_export(session, run.id)
        if data is None:
            raise SystemExit("The run has no export data yet.")
        sections = count(build_ic_note(data))

    def find(heading: str) -> dict[str, int]:
        empty = {"filled": 0, "missing": 0, "human": 0}
        return next((v for k, v in sections.items() if heading.lower() in k.lower()), empty)

    result = [{"heading": h, **find(h)} for h in tpl.NOTE_HEADINGS]
    print(json.dumps({"run": str(run.id)[:8], "sections": result}, indent=1))


if __name__ == "__main__":
    main()

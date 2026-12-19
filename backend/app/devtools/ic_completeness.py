"""Count how full each of the sample IC Note's 22 sections is for the latest nine-document run.

Prints counts only, never note text, so it is safe to run against confidential documents.
Run inside the backend container: docker exec -i <backend> python - < app/devtools/ic_completeness.py
"""
import io, json
from sqlalchemy import select
from docx import Document
from app.config import get_settings
from app.db import make_engine, make_session_factory
from app.models import Run
from app.exports.data import load_export
from app.exports.ic_note import build_ic_note
from app.exports import templates as tpl

Session = make_session_factory(make_engine(get_settings().database_url))
with Session() as s:
    runs = s.scalars(select(Run).order_by(Run.created_at.desc())).all()
    run = next(r for r in runs if len(r.document_ids) >= 9)
    note = build_ic_note(load_export(s, run.id))

doc = Document(io.BytesIO(note))
body = doc.element.body
sections, current = {}, None
HEAD = [h.lower() for h in tpl.NOTE_HEADINGS]
def starts(text, style):
    t = text.lower()
    if style.startswith('Heading'):
        return True
    return any(t.startswith(h) for h in HEAD)
def kind(text):
    if tpl.UNAVAILABLE in text: return 'missing'
    if '____' in text or 'analyst to complete' in text.lower(): return 'human'
    if text.lower().startswith(('source:', 'sources:')): return None
    return 'filled'
for child in body.iterchildren():
    tag = child.tag.split('}')[1]
    if tag == 'p':
        style = child.xpath('string(.//w:pStyle/@w:val)')
        text = ''.join(child.itertext()).strip()
        if text and starts(text, style):
            current = text; sections.setdefault(current, {'filled': 0, 'missing': 0, 'human': 0})
            if '____' in text: sections[current]['human'] += 1
            continue
        if current and text:
            k = kind(text)
            if k: sections[current][k] += 1
    elif tag == 'tbl' and current:
        rows = list(child.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr'))
        for tr in rows:
            cells = [''.join(tc.itertext()).strip() for tc in tr.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tc')]
            for c in cells[1:]:  # first cell is the row label
                k = kind(c) if c else 'human'
                if k: sections[current][k] += 1

# Match the sample's 22 headings (case-insensitive, the note may prefix numbers).
def find(h):
    for k, v in sections.items():
        if h.lower() in k.lower():
            return v
    return None
out = []
for h in tpl.NOTE_HEADINGS:
    v = find(h)
    out.append({'heading': h, **(v or {'filled': 0, 'missing': 0, 'human': 0, 'absent': True})})
print(json.dumps({'run': str(run.id)[:8], 'status': str(run.status), 'sections': out}))

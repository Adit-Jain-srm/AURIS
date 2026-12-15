"""Credit rating rationale: agency, grade, outlook, date, rated amount."""

from __future__ import annotations

import re

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.context import DocumentContext
from app.extraction.extractors.common import Finder, Hit
from app.extraction.periods import find_dates, parse_datetime
from app.extraction.units import Unit
from app.models import DocumentType, ValidationStatus

# Long-term scale, best to worst, as used by the Indian agencies.
LONG_TERM_SCALE = (
    "AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-",
    "BB+", "BB", "BB-", "B+", "B", "B-", "C", "D",
)  # fmt: skip
SHORT_TERM_SCALE = ("A1+", "A1", "A2+", "A2", "A3+", "A3", "A4+", "A4", "D")
OUTLOOKS = ("Stable", "Positive", "Negative", "Developing")

_AGENCY = (
    r"(?P<agency>Crisil|CRISIL|ICRA|CARE(?:\s+Ratings)?|India\s+Ratings|IND"
    r"|Acuite|Brickwork|Infomerics)"
)
_ACTIONS = r"Assigned|Reaffirmed|Upgraded|Downgraded|Withdrawn|Revised|Placed"
_LONG = re.compile(
    rf"Long\s+Term\s+Rating\s+{_AGENCY}\s+(?P<grade>(?:AAA|AA|A|BBB|BB|B|C|D)[+-]?)"
    rf"\s*/\s*(?P<outlook>{'|'.join(OUTLOOKS)})\s*\((?P<action>{_ACTIONS})\)",
    re.I,
)
_SHORT = re.compile(
    rf"Short\s+Term\s+Rating\s+{_AGENCY}\s+(?P<grade>A[1-4]\+?|D)\s*\((?P<action>{_ACTIONS})\)",
    re.I,
)
_FACILITY = re.compile(
    r"Total\s+Bank\s+Loan\s+Facilities\s+Rated\s+(?:Rs\.?|INR|₹)\s*(?P<amount>[\d,]+(?:\.\d+)?)"
    r"\s*(?P<unit>Crore|Cr)\b",
    re.I,
)
_DATE_LINE = re.compile(
    r"Rating\s+Rationale\s+(?P<date>[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4})\s*\|", re.I
)
_STAMP = re.compile(r"(?P<stamp>\d{1,2}/\d{1,2}/\d{2,4},\s*\d{1,2}:\d{2}\s*[AP]M)", re.I)


def _agency_name(raw: str) -> str:
    cleaned = " ".join(raw.split())
    return "Crisil" if cleaned.lower() == "crisil" else cleaned


class RatingExtractor:
    name = "rating-0.1.0"
    doc_types = (DocumentType.RATING_RATIONALE,)

    def extract(self, ctx: DocumentContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.RATING_RATIONALE)
        finder = Finder(ctx, pages=range(1, min(ctx.page_count, 2) + 1))

        long_term = finder.first(_LONG)
        if long_term:
            grade = long_term.group("grade").upper()
            status = (
                ValidationStatus.VALID
                if grade in LONG_TERM_SCALE
                else ValidationStatus.NEEDS_REVIEW
            )
            self._text(
                em, "rating.agency", _agency_name(long_term.group("agency")), long_term, "agency"
            )
            candidate = em.text("rating.long_term", grade, long_term.ref("grade"))
            candidate.status = status
            outlook = long_term.group("outlook").capitalize()
            self._text(em, "rating.outlook", outlook, long_term, "outlook")
            self._text(
                em, "rating.action", long_term.group("action").capitalize(), long_term, "action"
            )
        else:
            for key in ("rating.agency", "rating.long_term", "rating.outlook"):
                em.not_found(
                    key,
                    "no 'Long Term Rating <agency> <grade>/<outlook> (<action>)' line",
                )

        short = finder.first(_SHORT)
        if short:
            self._text(em, "rating.short_term", short.group("grade").upper(), short, "grade")
        else:
            em.not_found("rating.short_term", "no 'Short Term Rating' line")

        dated = finder.first(_DATE_LINE)
        found_dates = find_dates(dated.group("date")) if dated else []
        if dated and found_dates:
            em.date("rating.date", found_dates[0].value, dated.group("date"), dated.ref("date"))
        else:
            em.not_found("rating.date", "no dated 'Rating Rationale <date> | <city>' heading")

        facility = finder.first(_FACILITY)
        if facility:
            em.number(
                "rating.facility_amount",
                facility.number("amount"),
                Unit.INR_CRORE,
                facility.ref("amount", "unit"),
            )
        else:
            em.not_found("rating.facility_amount", "no 'Total Bank Loan Facilities Rated' amount")

        stamp = finder.first(_STAMP)
        if stamp:
            when = parse_datetime(stamp.group("stamp"))
            if when:
                em.datetime_(
                    "snapshot.retrieved_at", when, stamp.group("stamp"), stamp.ref("stamp")
                )
        return em.output()

    @staticmethod
    def _text(em: Emitter, key: str, value: str, hit: Hit, group: str) -> None:
        em.text(key, value, hit.ref(group))

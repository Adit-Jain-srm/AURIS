"""Capital Market Exposure summary (a one-slide deck): exposure, its date and the limits."""

from __future__ import annotations

import re

from app.extraction.base import Emitter, ExtractionOutput
from app.extraction.extractors.common import (
    Finder,
    ref_for_ruled_cell,
    share_counts,
)
from app.extraction.numbers import find_numbers
from app.extraction.periods import find_dates
from app.extraction.slides import SlideContext
from app.extraction.units import Unit
from app.models import DocumentType

_EXPOSURE = re.compile(
    r"Exposure\s+as\s+on\s+(?P<d>[A-Za-z]+\s+\d{1,2},?\s*\d{4})\s+(?P<n>\d[\d,]*(?:\.\d+)?)\s*Crores?",
    re.I,
)
_PCT_NETWORTH = re.compile(r"(?P<n>\d+(?:\.\d+)?)\s*%\s+of\s+net\s+worth", re.I)


class CmeExtractor:
    name = "cme-0.2.0"
    doc_types = (DocumentType.CME_EXPOSURE,)

    def extract(self, ctx: SlideContext) -> ExtractionOutput:
        em = Emitter(self.name, DocumentType.CME_EXPOSURE)
        finder = Finder(ctx)
        exposure = finder.first(_EXPOSURE)
        found = find_dates(exposure.group("d")) if exposure else []
        if exposure and found:
            em.number(
                "exposure.capital_market_total",
                exposure.number("n"),
                Unit.INR_CRORE,
                exposure.ref("n"),
            )
            em.date("exposure.as_of", found[0].value, exposure.group("d"), exposure.ref("d"))
        else:
            em.not_found(
                "exposure.capital_market_total", "no 'Exposure as on <date> <amount> Crore' line"
            )
            em.not_found("exposure.as_of", "no exposure date")
        self._limits(em, ctx)
        for label, key in (
            ("Bank existing shares", "holding.bank_existing_shares"),
            ("Bank proposed allotment shares", "holding.bank_proposed_allotment_shares"),
        ):
            for hit in share_counts(finder, label):
                em.number(key, hit.number("n"), Unit.SHARES, hit.ref())
        return em.output()

    @staticmethod
    def _limits(em: Emitter, ctx: SlideContext) -> None:
        for number in range(1, ctx.page_count + 1):
            for table in ctx.ruled_tables(number):
                grid = table.texts()
                header = next(
                    (r for r in grid if any("limits (regulatory)" in c.lower() for c in r)), None
                )
                if header is None:
                    continue
                columns = {
                    "regulatory": next(
                        i for i, c in enumerate(header) if "regulatory" in c.lower()
                    ),
                    "internal": next(i for i, c in enumerate(header) if "internal" in c.lower()),
                    "utilisation": next(i for i, c in enumerate(header) if "utili" in c.lower()),
                }
                keys = {
                    "regulatory": "exposure.limit_regulatory_pct_networth",
                    "internal": "exposure.limit_internal_pct_networth",
                    "utilisation": "exposure.utilisation_pct_networth",
                }
                for r_index, texts in enumerate(grid):
                    if not any("capital market exposure" in c.lower() for c in texts):
                        continue
                    for name, column in columns.items():
                        cell = (
                            table.rows[r_index][column]
                            if column < len(table.rows[r_index])
                            else None
                        )
                        if cell is None:
                            continue
                        match = _PCT_NETWORTH.search(cell.text)
                        numbers = find_numbers(match.group("n")) if match else []
                        if numbers:
                            em.number(
                                keys[name],
                                numbers[0].number,
                                Unit.PERCENT,
                                ref_for_ruled_cell(table.page, cell),
                                details={"basis": "% of net worth, as printed"},
                            )
                        else:
                            em.not_found(keys[name], f"no '<n>% of net worth' in the {name} cell")

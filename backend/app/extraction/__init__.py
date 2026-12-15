"""Structured fact extraction: documents in, cited, validated, comparable facts out.

AI extracts. Code calculates. Humans approve. This package is the first of the three: it turns
the text and scans read by `app.ingestion` into typed facts (value, unit, period, basis,
source page and exact location, confidence), compares competing sources, and raises
exceptions instead of guessing. It is rule-based and runs entirely locally: no document text
is sent to any outside service.
"""

# Bump when extraction output can change, so a run records exactly which logic produced it.
EXTRACTION_VERSION = "extract-0.1.0"

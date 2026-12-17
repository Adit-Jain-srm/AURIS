"""Human review: workflow gates, audited corrections, lineage, change propagation, sign-off.

*AI extracts. Code calculates. Humans approve.* Nothing in this package edits a stored
reading in place. A reviewer's decision is a new canonical row that supersedes the old one,
plus an append-only review event that records who, when, why, and the before and after.
"""

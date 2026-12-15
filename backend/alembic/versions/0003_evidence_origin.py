"""evidence origin

Records who created each evidence row: ingestion (what the page itself says) or extraction
(a region cut out to cite a value, such as a whole table row). Extraction used to read every
OCR evidence row back as scan text, including rows it had created on an earlier run, which
duplicated text on re-runs. It now reads ingestion rows only.

Existing rows are all marked "ingestion", because nothing in them says otherwise. A database
that already ran extraction on scanned documents should re-ingest those documents.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("evidence") as batch:
        batch.add_column(
            sa.Column(
                "origin",
                sa.Enum("ingestion", "extraction", name="evidenceorigin", native_enum=False, length=32),
                nullable=False,
                server_default="ingestion",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("evidence") as batch:
        batch.drop_column("origin")

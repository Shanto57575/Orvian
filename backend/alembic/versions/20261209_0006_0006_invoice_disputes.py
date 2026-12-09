"""add invoice dispute fields

Revision ID: 0006_invoice_disputes
Revises: 0005_document_rag
Create Date: 2026-12-09 12:00:00.000000

Additive only: two nullable columns on invoices plus check constraints. Existing rows are
valid unchanged (both columns NULL), so no backfill and no table rewrite is needed.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0006_invoice_disputes"
down_revision: str | None = "0005_document_rag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.add_column(sa.Column("disputed_on", sa.Date(), nullable=True))
        batch.add_column(sa.Column("dispute_reason", sa.String(length=32), nullable=True))
        batch.create_check_constraint(
            "ck_invoices_dispute_pair", "(disputed_on IS NULL) = (dispute_reason IS NULL)"
        )
        batch.create_check_constraint(
            "ck_invoices_dispute_after_issue", "disputed_on IS NULL OR disputed_on >= issue_date"
        )
        batch.create_check_constraint(
            "ck_invoices_dispute_reason",
            "dispute_reason IS NULL OR dispute_reason IN ('pricing', 'duplicate_billing', "
            "'tax_error', 'short_shipment', 'damaged_goods')",
        )


def downgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.drop_constraint("ck_invoices_dispute_reason", type_="check")
        batch.drop_constraint("ck_invoices_dispute_after_issue", type_="check")
        batch.drop_constraint("ck_invoices_dispute_pair", type_="check")
        batch.drop_column("dispute_reason")
        batch.drop_column("disputed_on")

"""payment references for CSV import, and row-level security for the AI's queries

Revision ID: 0008_company_workspaces
Revises: 0007_conversations
Create Date: 2026-12-25 18:00:00.000000

Additive: one nullable column, one role and policies that apply only to that role. The table
owner (the role the app connects as) is not affected, so code from before this migration
keeps working. Code from after it needs the role: apply this migration before deploying.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_company_workspaces"
down_revision: str | None = "0007_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READER_ROLE = "orvian_reader"
# Table -> the column that says which company a row belongs to.
TABLES = {
    "accounts": "id",
    "customers": "account_id",
    "invoices": "account_id",
    "payments": "account_id",
    "policy_documents": "account_id",
    "document_chunks": "account_id",
}


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch:
        batch.add_column(sa.Column("external_ref", sa.String(length=64), nullable=True))
        batch.create_unique_constraint("uq_payments_account_ref", ["account_id", "external_ref"])

    if op.get_bind().dialect.name != "postgresql":
        return
    # No LOGIN: the app switches to it inside a transaction (see app/db/session.py). Roles
    # belong to the whole server, so it may already exist from another database or branch.
    op.execute(
        f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{READER_ROLE}') THEN
                CREATE ROLE {READER_ROLE} NOLOGIN;
            END IF;
        END $$
        """
    )
    op.execute(f"GRANT {READER_ROLE} TO CURRENT_USER")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {READER_ROLE}")
    for table, column in TABLES.items():
        op.execute(f"GRANT SELECT ON {table} TO {READER_ROLE}")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_same_company ON {table} FOR SELECT TO {READER_ROLE} "
            f"USING ({column} = NULLIF(current_setting('app.account_id', true), '')::uuid)"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in TABLES:
            op.execute(f"DROP POLICY IF EXISTS {table}_same_company ON {table}")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            op.execute(f"REVOKE SELECT ON {table} FROM {READER_ROLE}")
        # The role itself stays: it belongs to the server and may be used by another database.
        op.execute(f"REVOKE USAGE ON SCHEMA public FROM {READER_ROLE}")
    with op.batch_alter_table("payments") as batch:
        batch.drop_constraint("uq_payments_account_ref", type_="unique")
        batch.drop_column("external_ref")

"""012_signature_name_and_reason

Stores the signer's printed name (as it was at signing time) and the signer's stated reason on
each electronic signature, so a signed record shows who signed, when, what it meant and why
without joining other tables (21 CFR 11.50 signature manifestation).

Existing signatures get the signer's current name; their reasons were never stored and stay
empty.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-04 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "electronic_signatures", sa.Column("signer_name", sa.String(length=255), nullable=True)
    )
    op.add_column("electronic_signatures", sa.Column("reason", sa.Text(), nullable=True))
    op.execute(
        """
        UPDATE electronic_signatures s
        SET signer_name = trim(u.first_name || ' ' || u.last_name)
        FROM users u
        WHERE u.id = s.user_id AND s.signer_name IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("electronic_signatures", "reason")
    op.drop_column("electronic_signatures", "signer_name")

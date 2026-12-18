"""011_unique_user_email

An email address identifies exactly one account across all organizations. Before this, the
same email could be registered in two organizations, which made sign-in ambiguous and caused
password resets for that address to be silently skipped.

The upgrade refuses to run while duplicates exist rather than guessing which account to keep.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE users SET email = lower(trim(email)) WHERE email <> lower(trim(email))")
    )
    duplicates = conn.execute(
        sa.text(
            "SELECT email, count(*) FROM users GROUP BY email HAVING count(*) > 1 ORDER BY email"
        )
    ).all()
    if duplicates:
        listed = ", ".join(f"{email} ({count} accounts)" for email, count in duplicates)
        raise RuntimeError(
            "Cannot make user emails unique: these addresses belong to more than one account: "
            f"{listed}. Change or remove the extra accounts, then run the migration again."
        )

    op.drop_constraint("uq_users_org_email", "users", type_="unique")
    op.create_unique_constraint("uq_users_email", "users", ["email"])


def downgrade() -> None:
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.create_unique_constraint("uq_users_org_email", "users", ["organization_id", "email"])

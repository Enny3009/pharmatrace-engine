"""006_ledger_integrity_hardening

Adds the columns needed for end-to-end ledger integrity:

* batches.created_by          - Separation-of-Duties anchor for batch release
* outbox_events.available_at  - exponential back-off scheduling for the relayer
* outbox_events.last_error    - last delivery failure, surfaced in the DLQ view
* idempotency_keys.request_method
* stock_transfers.completed_by

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("batches", sa.Column("created_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_batches_created_by_users",
        "batches",
        "users",
        ["created_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_batches_created_by", "batches", ["created_by"])

    op.add_column(
        "outbox_events",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.add_column("outbox_events", sa.Column("last_error", sa.Text(), nullable=True))
    op.create_index(
        "ix_outbox_events_status_available_at", "outbox_events", ["status", "available_at"]
    )

    op.add_column(
        "idempotency_keys",
        sa.Column("request_method", sa.String(length=10), nullable=False, server_default="POST"),
    )

    op.add_column("stock_transfers", sa.Column("completed_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_stock_transfers_completed_by_users",
        "stock_transfers",
        "users",
        ["completed_by"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "approval_requests", sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("approval_requests", "rejected_at")
    op.drop_constraint(
        "fk_stock_transfers_completed_by_users", "stock_transfers", type_="foreignkey"
    )
    op.drop_column("stock_transfers", "completed_by")
    op.drop_column("idempotency_keys", "request_method")
    op.drop_index("ix_outbox_events_status_available_at", table_name="outbox_events")
    op.drop_column("outbox_events", "last_error")
    op.drop_column("outbox_events", "available_at")
    op.drop_index("ix_batches_created_by", table_name="batches")
    op.drop_constraint("fk_batches_created_by_users", "batches", type_="foreignkey")
    op.drop_column("batches", "created_by")

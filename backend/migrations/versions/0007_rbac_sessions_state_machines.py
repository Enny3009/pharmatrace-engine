"""007_rbac_sessions_state_machines

* Seeds the permission catalog and backfills default role -> permission grants for every
  existing tenant (creating any missing standard roles).
* Session security: refresh_tokens (rotation + reuse detection), password_reset_tokens,
  users.password_changed_at / tokens_valid_after / phone.
* purchase_orders: po_number unique per organization (was global); approved_at.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02 00:00:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _seed_permissions() -> None:
    # Imported here (not at module top) so the catalog is the single source of truth.
    from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, PERMISSIONS, ROLE_DESCRIPTIONS

    bind = op.get_bind()
    perm_ids: dict[str, uuid.UUID] = {
        row.name: row.id for row in bind.execute(sa.text("SELECT id, name FROM permissions"))
    }
    for name, description in PERMISSIONS.items():
        if name not in perm_ids:
            pid = uuid.uuid4()
            bind.execute(
                sa.text("INSERT INTO permissions (id, name, description) VALUES (:id, :n, :d)"),
                {"id": pid, "n": name, "d": description},
            )
            perm_ids[name] = pid

    org_ids = [row.id for row in bind.execute(sa.text("SELECT id FROM organizations"))]
    for org_id in org_ids:
        roles = {
            row.name: row.id
            for row in bind.execute(
                sa.text("SELECT id, name FROM roles WHERE organization_id = :o"), {"o": org_id}
            )
        }
        for role_name, perms in DEFAULT_ROLE_PERMISSIONS.items():
            role_id = roles.get(role_name)
            if role_id is None:
                role_id = uuid.uuid4()
                bind.execute(
                    sa.text(
                        "INSERT INTO roles (id, organization_id, name, description, created_at, updated_at) "
                        "VALUES (:id, :o, :n, :d, NOW(), NOW())"
                    ),
                    {"id": role_id, "o": org_id, "n": role_name, "d": ROLE_DESCRIPTIONS[role_name]},
                )
            for perm in perms:
                bind.execute(
                    sa.text(
                        "INSERT INTO role_permissions (role_id, permission_id) VALUES (:r, :p) "
                        "ON CONFLICT DO NOTHING"
                    ),
                    {"r": role_id, "p": perm_ids[perm]},
                )


def upgrade() -> None:
    # --- users: session invalidation & profile ---
    op.add_column(
        "users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "users", sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=True))

    # --- refresh tokens ---
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaced_by_id", sa.Uuid(), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    # --- password reset tokens ---
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])

    # --- purchase orders: per-tenant PO numbers ---
    op.drop_index("ix_purchase_orders_po_number", table_name="purchase_orders")
    op.create_index("ix_purchase_orders_po_number", "purchase_orders", ["po_number"], unique=False)
    op.create_unique_constraint(
        "uq_po_org_number", "purchase_orders", ["organization_id", "po_number"]
    )
    op.add_column(
        "purchase_orders", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True)
    )

    _seed_permissions()


def downgrade() -> None:
    op.drop_column("purchase_orders", "approved_at")
    op.drop_constraint("uq_po_org_number", "purchase_orders", type_="unique")
    op.drop_index("ix_purchase_orders_po_number", table_name="purchase_orders")
    op.create_index("ix_purchase_orders_po_number", "purchase_orders", ["po_number"], unique=True)
    op.drop_table("password_reset_tokens")
    op.drop_table("refresh_tokens")
    op.drop_column("users", "phone")
    op.drop_column("users", "tokens_valid_after")
    op.drop_column("users", "password_changed_at")
    op.execute("DELETE FROM role_permissions")

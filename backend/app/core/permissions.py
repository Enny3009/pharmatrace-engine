"""
Fine-grained permission catalog and the default role -> permission matrix.

Authorization is checked against *permissions*, never role names: roles are just named,
tenant-editable bundles of permissions (``PUT /roles/{id}/permissions``). The permission set
is loaded from the database on every request, so revoking a grant takes effect immediately
- it is not frozen into a JWT.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import Permission, Role, RolePermission

PERMISSIONS: dict[str, str] = {
    # Identity & access
    "user.read": "View organization users",
    "user.manage": "Create, update, deactivate users and change their roles",
    "role.read": "View roles and their permissions",
    "role.manage": "Create, edit and delete custom roles and their permissions",
    # Master data
    "supplier.read": "View suppliers",
    "supplier.manage": "Create, update and deactivate suppliers",
    "supplier.approve": "Qualify, approve or suspend suppliers",
    "product.read": "View the product catalog",
    "product.manage": "Create, update and deactivate products and categories",
    "warehouse.read": "View warehouses and storage locations",
    "warehouse.manage": "Create, update and deactivate warehouses and locations",
    # Procurement & receiving
    "purchase_order.read": "View purchase orders",
    "purchase_order.create": "Draft, edit, submit and cancel purchase orders",
    "purchase_order.approve": "Approve or reject purchase orders",
    "receipt.read": "View goods receipts",
    "receipt.create": "Log goods receipts against purchase orders",
    "inspection.perform": "Perform receiving quality inspections",
    # Batches
    "batch.read": "View batches, lots and genealogy",
    "batch.release": "Sign 21 CFR Part 11 batch release",
    "batch.quarantine": "Place batches on quarantine hold",
    "batch.recall": "Initiate batch recalls",
    # Inventory
    "inventory.read": "View inventory, movements and FEFO recommendations",
    "inventory.issue": "Issue and return stock",
    "inventory.adjust": "Request inventory adjustments",
    "inventory.adjust.approve": "Approve and execute inventory adjustments",
    "inventory.transfer": "Request, start and complete stock transfers",
    "inventory.transfer.approve": "Approve stock transfers",
    "inventory.write_off": "Write off damaged or expired stock (e-signature required)",
    # Cold chain
    "temperature.read": "View temperature records, devices and excursions",
    "temperature.manage": "Register devices and record manual readings",
    "temperature.excursion.resolve": "Investigate and resolve temperature excursions",
    # Compliance & quality
    "compliance.read": "View compliance incidents and rules",
    "compliance.manage": "Create, assign and update compliance incidents",
    "compliance.resolve": "Resolve and close compliance incidents",
    "compliance.rules.manage": "Create, edit, enable and disable compliance rules",
    "approval.read": "View approval requests",
    "approval.decide": "Approve or reject approval requests",
    "audit.read": "View the audit ledger",
    "audit.verify": "Run cryptographic audit-chain verification",
    "certificate.read": "View and download Certificates of Analysis",
    # Reporting & operations
    "report.read": "View operational and compliance reports",
    "report.export": "Generate report exports",
    "ops.manage": "Operate dead-letter queues and integration replays",
    "api_key.manage": "Create and revoke API keys for integrations",
}

_ALL = frozenset(PERMISSIONS)
_READ = frozenset(p for p in PERMISSIONS if p.endswith(".read"))

DEFAULT_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "OWNER": _ALL,
    "ADMIN": _ALL,
    "INVENTORY_MANAGER": _READ - {"user.read", "role.read"}
    | {
        "warehouse.manage",
        "product.manage",
        "inventory.issue",
        "inventory.adjust",
        "inventory.adjust.approve",
        "inventory.transfer",
        "inventory.transfer.approve",
        "inventory.write_off",
        "approval.decide",
        "batch.quarantine",
        "report.export",
    },
    "WAREHOUSE_STAFF": frozenset(
        {
            "product.read",
            "warehouse.read",
            "purchase_order.read",
            "receipt.read",
            "receipt.create",
            "batch.read",
            "inventory.read",
            "inventory.issue",
            "inventory.adjust",
            "inventory.transfer",
            "temperature.read",
            "temperature.manage",
            "approval.read",
        }
    ),
    "PROCUREMENT_OFFICER": frozenset(
        {
            "supplier.read",
            "supplier.manage",
            "product.read",
            "warehouse.read",
            "purchase_order.read",
            "purchase_order.create",
            "receipt.read",
            "inventory.read",
            "report.read",
            "approval.read",
        }
    ),
    "QA_OFFICER": _READ - {"user.read", "role.read"}
    | {
        "inspection.perform",
        "batch.release",
        "batch.quarantine",
        "batch.recall",
        "supplier.approve",
        "purchase_order.approve",
        "inventory.adjust.approve",
        "approval.decide",
        "temperature.excursion.resolve",
        "compliance.manage",
        "compliance.resolve",
        "audit.verify",
    },
    "COMPLIANCE_OFFICER": _READ - {"user.read", "role.read"}
    | {
        "supplier.approve",
        "temperature.excursion.resolve",
        "compliance.manage",
        "compliance.resolve",
        "compliance.rules.manage",
        "audit.verify",
        "batch.quarantine",
        "batch.recall",
        "report.export",
    },
    "MANAGER": _READ
    | {
        "purchase_order.approve",
        "inventory.adjust.approve",
        "inventory.transfer.approve",
        "approval.decide",
        "report.export",
    },
    "LAB_TECHNICIAN": frozenset(
        {"product.read", "batch.read", "inventory.read", "inventory.issue", "temperature.read"}
    ),
    "VIEWER": _READ - {"audit.read", "user.read", "role.read"},
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "OWNER": "Organization owner with full control",
    "ADMIN": "System administrator managing configuration and users",
    "INVENTORY_MANAGER": "Manages stock levels, transfers and adjustments",
    "WAREHOUSE_STAFF": "Receives shipments and performs stock movements",
    "PROCUREMENT_OFFICER": "Manages suppliers and purchase orders",
    "QA_OFFICER": "Quality assurance: inspections, quarantines and batch release",
    "COMPLIANCE_OFFICER": "Regulatory compliance, incidents and audit oversight",
    "MANAGER": "Approver for purchase orders, adjustments and transfers",
    "LAB_TECHNICIAN": "Laboratory technician issuing material for formulation",
    "VIEWER": "Read-only access",
}

SYSTEM_ROLES = frozenset(DEFAULT_ROLE_PERMISSIONS)


async def ensure_permission_catalog(db: AsyncSession) -> dict[str, Permission]:
    """Idempotently upserts the permission catalog and returns it keyed by name."""
    existing = {p.name: p for p in (await db.execute(select(Permission))).scalars()}
    for name, description in PERMISSIONS.items():
        if name not in existing:
            perm = Permission(name=name, description=description)
            db.add(perm)
            existing[name] = perm
    await db.flush()
    return existing


async def grant_permissions(db: AsyncSession, role: Role, names: frozenset[str] | set[str]) -> None:
    catalog = await ensure_permission_catalog(db)
    for name in sorted(names):
        db.add(RolePermission(role_id=role.id, permission_id=catalog[name].id))
    await db.flush()


async def provision_default_roles(db: AsyncSession, organization_id) -> dict[str, Role]:  # noqa: ANN001
    """Creates the standard role set for a new tenant with its default permissions."""
    roles: dict[str, Role] = {}
    for name, perms in DEFAULT_ROLE_PERMISSIONS.items():
        role = Role(organization_id=organization_id, name=name, description=ROLE_DESCRIPTIONS[name])
        db.add(role)
        await db.flush()
        await grant_permissions(db, role, perms)
        roles[name] = role
    return roles

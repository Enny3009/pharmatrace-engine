# app/api/v1/router.py
from fastapi import APIRouter

from app.api.v1 import (
    adjustments,
    api_keys,
    approvals,
    audit,
    auth,
    batches,
    certificates,
    compliance,
    health,
    inspections,
    inventory,
    meta,
    notifications,
    ops,
    product_categories,
    products,
    purchase_orders,
    receipts,
    reports,
    roles,
    suppliers,
    temperature,
    transfers,
    users,
    warehouses,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(meta.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(api_keys.router)
api_router.include_router(warehouses.router)
api_router.include_router(warehouses.locations_router)
api_router.include_router(products.router)
api_router.include_router(product_categories.router)
api_router.include_router(suppliers.router)
api_router.include_router(purchase_orders.router)
api_router.include_router(receipts.router)
api_router.include_router(receipts.alias_router)
api_router.include_router(inspections.router)
api_router.include_router(inventory.router)
api_router.include_router(adjustments.router)
api_router.include_router(transfers.router)
api_router.include_router(batches.router)
api_router.include_router(approvals.router)
api_router.include_router(compliance.router)
api_router.include_router(notifications.router)
api_router.include_router(reports.router)
api_router.include_router(audit.router)
api_router.include_router(audit.alias_router)
api_router.include_router(temperature.router)
api_router.include_router(certificates.router)
api_router.include_router(ops.router)

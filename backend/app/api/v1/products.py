"""Product catalog (soft-deleted via status=INACTIVE; history is never removed)."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, apply_update, get_owned, page_params, paginate
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest
from app.models.batch import Batch
from app.models.inventory import Inventory
from app.models.product import Product, ProductCategory
from app.models.purchase_order import PurchaseOrder, PurchaseOrderItem
from app.models.user import User
from app.schemas.batch import BatchRead
from app.schemas.common import BulkDeleteRequest, BulkDeleteResult, PaginatedResponse
from app.schemas.inventory import InventoryRead
from app.schemas.product import ProductCreate, ProductRead, ProductUpdate
from app.services import deletion_service
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/products", tags=["Product Catalog"])

_SORTABLE = {"name": Product.name, "sku": Product.sku, "created_at": Product.created_at}
_OPEN_PO_STATUSES = ("DRAFT", "PENDING_APPROVAL", "APPROVED", "PARTIALLY_RECEIVED")


async def _check_category(
    db: AsyncSession, org_id: uuid.UUID, category_id: uuid.UUID | None
) -> None:
    if category_id is not None:
        await get_owned(db, ProductCategory, category_id, org_id, label="Product category")


@router.post(
    "", response_model=ProductRead, status_code=status.HTTP_201_CREATED, summary="Create product"
)
async def create_product(
    payload: ProductCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> Product:
    sku = payload.sku.strip().upper()
    clash = (
        await db.execute(
            select(Product.id).where(
                Product.organization_id == current_user.organization_id, Product.sku == sku
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise DuplicateRequest(f"Product with SKU '{sku}' already exists.", code="SKU_TAKEN")
    await _check_category(db, current_user.organization_id, payload.category_id)

    data = payload.model_dump(exclude={"sku", "dosage_form"})
    product = Product(
        organization_id=current_user.organization_id,
        sku=sku,
        dosage_form=payload.dosage_form.value,
        status="ACTIVE",
        **data,
    )
    db.add(product)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="PRODUCT_CREATED",
        entity_type="PRODUCT",
        entity_id=product.id,
        old_values=None,
        new_values={"sku": sku, "dosage_form": product.dosage_form, **data},
        event_type="product.created",
    )
    await db.commit()
    await db.refresh(product)
    return product


@router.get("", response_model=PaginatedResponse[ProductRead], summary="List products")
async def list_products(
    search: str | None = Query(None, description="Matches SKU, name, generic or brand name"),
    status_filter: str | None = Query(
        "ACTIVE", alias="status", description="ACTIVE, INACTIVE or ALL"
    ),
    category_id: uuid.UUID | None = None,
    storage_type: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.read"),
) -> PaginatedResponse[ProductRead]:
    stmt = select(Product).where(Product.organization_id == current_user.organization_id)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Product.sku.ilike(like),
                Product.name.ilike(like),
                Product.generic_name.ilike(like),
                Product.brand_name.ilike(like),
            )
        )
    if status_filter and status_filter.upper() != "ALL":
        stmt = stmt.where(Product.status == status_filter.upper())
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    if storage_type:
        stmt = stmt.where(Product.storage_type == storage_type.upper())
    return await paginate(
        db, stmt, params, ProductRead, sortable=_SORTABLE, default_sort=Product.name
    )


@router.get("/{product_id}", response_model=ProductRead, summary="Get product")
async def get_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.read"),
) -> Product:
    return await get_owned(db, Product, product_id, current_user.organization_id, label="Product")


@router.patch("/{product_id}", response_model=ProductRead, summary="Update product")
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> Product:
    product = await get_owned(
        db, Product, product_id, current_user.organization_id, label="Product", lock=True
    )
    changes = payload.model_dump(exclude_unset=True)
    await _check_category(db, current_user.organization_id, changes.get("category_id"))
    lo = changes.get("min_temperature", product.min_temperature)
    hi = changes.get("max_temperature", product.max_temperature)
    if lo > hi:
        raise DomainError(
            "The minimum temperature cannot be higher than the maximum temperature.",
            code="INVALID_TEMPERATURE_RANGE",
        )
    await apply_update(
        db,
        product,
        changes,
        actor=current_user,
        action="PRODUCT_UPDATED",
        entity_type="PRODUCT",
        event_type="product.updated",
    )
    await db.commit()
    await db.refresh(product)
    return product


@router.delete(
    "/{product_id}", response_model=ProductRead, summary="Deactivate product (soft delete)"
)
async def deactivate_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> Product:
    product = await get_owned(
        db, Product, product_id, current_user.organization_id, label="Product", lock=True
    )
    if product.status == "INACTIVE":
        raise DomainError("Product is already inactive.", code="NO_CHANGE", status_code=409)

    # A product still physically in the building, or still on order, must stay in the catalog:
    # otherwise stock would exist (or arrive) for a product nobody can pick, count or receive.
    on_hand = (
        await db.execute(
            select(func.coalesce(func.sum(Inventory.quantity_on_hand), 0)).where(
                Inventory.organization_id == current_user.organization_id,
                Inventory.product_id == product.id,
            )
        )
    ).scalar_one()
    if on_hand > 0:
        raise DomainError(
            f"{product.name} still has {on_hand.normalize():f} units in stock. "
            "Issue, transfer or write off the stock before deactivating it.",
            code="PRODUCT_HAS_STOCK",
            details={"quantity_on_hand": str(on_hand)},
            status_code=409,
        )
    open_orders = (
        await db.execute(
            select(func.count(func.distinct(PurchaseOrder.id)))
            .select_from(PurchaseOrderItem)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
            .where(
                PurchaseOrder.organization_id == current_user.organization_id,
                PurchaseOrderItem.product_id == product.id,
                PurchaseOrder.status.in_(_OPEN_PO_STATUSES),
            )
        )
    ).scalar_one()
    if open_orders:
        raise DomainError(
            f"{product.name} is on {open_orders} open purchase order(s). "
            "Receive or cancel them before deactivating it.",
            code="PRODUCT_ON_OPEN_ORDER",
            details={"open_purchase_orders": open_orders},
            status_code=409,
        )

    await apply_update(
        db,
        product,
        {"status": "INACTIVE"},
        actor=current_user,
        action="PRODUCT_DEACTIVATED",
        entity_type="PRODUCT",
        event_type="product.deactivated",
    )
    await db.commit()
    await db.refresh(product)
    return product


@router.post("/{product_id}/reactivate", response_model=ProductRead, summary="Reactivate product")
async def reactivate_product(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> Product:
    product = await get_owned(
        db, Product, product_id, current_user.organization_id, label="Product", lock=True
    )
    if product.status == "ACTIVE":
        raise DomainError("Product is already active.", code="NO_CHANGE", status_code=409)
    if product.category_id is not None:
        category = await db.get(ProductCategory, product.category_id)
        if category is not None and category.status != "ACTIVE":
            raise DomainError(
                f"The category '{category.name}' is inactive. Reactivate the category first.",
                code="CATEGORY_INACTIVE",
                status_code=409,
            )
    await apply_update(
        db,
        product,
        {"status": "ACTIVE"},
        actor=current_user,
        action="PRODUCT_REACTIVATED",
        entity_type="PRODUCT",
        event_type="product.reactivated",
    )
    await db.commit()
    await db.refresh(product)
    return product


@router.get(
    "/{product_id}/batches",
    response_model=PaginatedResponse[BatchRead],
    summary="Batches of a product",
)
async def product_batches(
    product_id: uuid.UUID,
    quality_status: str | None = None,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("batch.read"),
) -> PaginatedResponse[BatchRead]:
    await get_owned(db, Product, product_id, current_user.organization_id, label="Product")
    stmt = select(Batch).where(
        Batch.organization_id == current_user.organization_id, Batch.product_id == product_id
    )
    if quality_status:
        stmt = stmt.where(Batch.quality_status == quality_status.upper())
    return await paginate(
        db,
        stmt,
        params,
        BatchRead,
        sortable={"expiry_date": Batch.expiry_date, "created_at": Batch.created_at},
        default_sort=Batch.expiry_date,
    )


@router.get(
    "/{product_id}/inventory",
    response_model=PaginatedResponse[InventoryRead],
    summary="Inventory of a product",
)
async def product_inventory(
    product_id: uuid.UUID,
    params: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_db),
    current_user: User = require("inventory.read"),
) -> PaginatedResponse[InventoryRead]:
    await get_owned(db, Product, product_id, current_user.organization_id, label="Product")
    stmt = select(Inventory).where(
        Inventory.organization_id == current_user.organization_id,
        Inventory.product_id == product_id,
    )
    return await paginate(
        db,
        stmt,
        params,
        InventoryRead,
        sortable={"quantity_available": Inventory.quantity_available},
        default_sort=Inventory.created_at,
    )


@router.post(
    "/delete",
    response_model=BulkDeleteResult,
    summary="Delete unused products permanently",
    description="Deletes each product that nothing refers to yet. Anything with history is "
    "skipped with the reason (deactivate it instead). Recorded in the audit ledger.",
)
async def delete_products(
    payload: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> BulkDeleteResult:
    return await deletion_service.bulk_delete(
        db, current_user, payload.ids, deletion_service.PRODUCT
    )

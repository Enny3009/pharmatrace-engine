import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import apply_update, get_owned
from app.api.deps import require
from app.core.database import get_db
from app.core.exceptions import DomainError, DuplicateRequest
from app.models.product import Product, ProductCategory
from app.models.user import User
from app.schemas.common import BulkDeleteRequest, BulkDeleteResult
from app.schemas.product import ProductCategoryCreate, ProductCategoryRead, ProductCategoryUpdate
from app.services import deletion_service
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/product-categories", tags=["Product Catalog"])


async def _ensure_unique(
    db: AsyncSession, org_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None
) -> None:
    stmt = select(ProductCategory.id).where(
        ProductCategory.organization_id == org_id, func.lower(ProductCategory.name) == name.lower()
    )
    if exclude is not None:
        stmt = stmt.where(ProductCategory.id != exclude)
    if (await db.execute(stmt)).scalar_one_or_none() is not None:
        raise DuplicateRequest(f"Category '{name}' already exists.", code="CATEGORY_EXISTS")


@router.get("", response_model=list[ProductCategoryRead], summary="List product categories")
async def list_categories(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.read"),
) -> list[ProductCategory]:
    stmt = select(ProductCategory).where(
        ProductCategory.organization_id == current_user.organization_id
    )
    if not include_inactive:
        stmt = stmt.where(ProductCategory.status == "ACTIVE")
    return list((await db.execute(stmt.order_by(ProductCategory.name))).scalars())


@router.post(
    "",
    response_model=ProductCategoryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create category",
)
async def create_category(
    payload: ProductCategoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> ProductCategory:
    name = payload.name.strip()
    await _ensure_unique(db, current_user.organization_id, name)
    category = ProductCategory(
        organization_id=current_user.organization_id, name=name, description=payload.description
    )
    db.add(category)
    await db.flush()
    await LedgerService.record(
        db,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
        action="PRODUCT_CATEGORY_CREATED",
        entity_type="PRODUCT_CATEGORY",
        entity_id=category.id,
        old_values=None,
        new_values={"name": name, "description": payload.description},
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.patch("/{category_id}", response_model=ProductCategoryRead, summary="Update category")
async def update_category(
    category_id: uuid.UUID,
    payload: ProductCategoryUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> ProductCategory:
    category = await get_owned(
        db,
        ProductCategory,
        category_id,
        current_user.organization_id,
        label="Product category",
        lock=True,
    )
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        await _ensure_unique(db, current_user.organization_id, changes["name"], exclude=category.id)
    await apply_update(
        db,
        category,
        changes,
        actor=current_user,
        action="PRODUCT_CATEGORY_UPDATED",
        entity_type="PRODUCT_CATEGORY",
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.delete("/{category_id}", response_model=ProductCategoryRead, summary="Deactivate category")
async def deactivate_category(
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> ProductCategory:
    category = await get_owned(
        db,
        ProductCategory,
        category_id,
        current_user.organization_id,
        label="Product category",
        lock=True,
    )
    in_use = (
        await db.execute(
            select(func.count())
            .select_from(Product)
            .where(Product.category_id == category.id, Product.status == "ACTIVE")
        )
    ).scalar_one()
    if in_use:
        raise DomainError(
            "Category still has active products; reassign them first.",
            code="CATEGORY_IN_USE",
            details={"active_products": in_use},
            status_code=409,
        )
    await apply_update(
        db,
        category,
        {"status": "INACTIVE"},
        actor=current_user,
        action="PRODUCT_CATEGORY_DEACTIVATED",
        entity_type="PRODUCT_CATEGORY",
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.post(
    "/{category_id}/reactivate",
    response_model=ProductCategoryRead,
    summary="Reactivate category",
)
async def reactivate_category(
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> ProductCategory:
    category = await get_owned(
        db,
        ProductCategory,
        category_id,
        current_user.organization_id,
        label="Product category",
        lock=True,
    )
    if category.status == "ACTIVE":
        raise DomainError("Category is already active.", code="NO_CHANGE", status_code=409)
    await apply_update(
        db,
        category,
        {"status": "ACTIVE"},
        actor=current_user,
        action="PRODUCT_CATEGORY_REACTIVATED",
        entity_type="PRODUCT_CATEGORY",
    )
    await db.commit()
    await db.refresh(category)
    return category


@router.post(
    "/delete",
    response_model=BulkDeleteResult,
    summary="Delete unused categories permanently",
    description="Deletes each categorie that nothing refers to yet. Anything with history is "
    "skipped with the reason (deactivate it instead). Recorded in the audit ledger.",
)
async def delete_categories(
    payload: BulkDeleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = require("product.manage"),
) -> BulkDeleteResult:
    return await deletion_service.bulk_delete(
        db, current_user, payload.ids, deletion_service.CATEGORY
    )

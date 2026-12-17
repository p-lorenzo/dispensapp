from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import col, func, select

from ..events import publish
from ..models import Product, RecipeIngredient, ShoppingItem, WeekPlanRecipe
from ..services.catalog import DEFAULT_AISLES
from ..services.planning import merge_products, sync_recipe_items
from ..units import normalize_name
from .deps import CurrentUser, DbSession
from .schemas import ProductMergeIn, ProductOut, ProductPatch

router = APIRouter(prefix="/api", tags=["products"])


def product_out(p: Product) -> ProductOut:
    return ProductOut(id=p.id, name=p.name, label=p.label, aisle=p.aisle, is_pantry_staple=p.is_pantry_staple)


@router.get("/products")
def search_products(
    session: DbSession,
    _user: CurrentUser,
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=500)] = 20,
) -> list[ProductOut]:
    """Autocomplete: prefix matches first, then most-used products."""
    usage = (
        select(ShoppingItem.product_id, func.count().label("uses"))
        .group_by(col(ShoppingItem.product_id))
        .subquery()
    )
    stmt = select(Product).outerjoin(usage, usage.c.product_id == Product.id)
    key = normalize_name(q)
    if key:
        stmt = stmt.where(col(Product.name).contains(key)).order_by(col(Product.name).startswith(key).desc())
    stmt = stmt.order_by(func.coalesce(usage.c.uses, 0).desc(), col(Product.name)).limit(limit)
    return [product_out(p) for p in session.exec(stmt)]


@router.patch("/products/{product_id}")
def update_product(product_id: int, body: ProductPatch, session: DbSession, _user: CurrentUser) -> ProductOut:
    product = session.get(Product, product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "product not found")
    changes = body.model_dump(exclude_unset=True)
    if "label" in changes and changes["label"]:
        product.label = changes["label"].strip()
    if "aisle" in changes:
        product.aisle = changes["aisle"] or None
    pantry_changed = "is_pantry_staple" in changes and changes["is_pantry_staple"] != product.is_pantry_staple
    if pantry_changed:
        product.is_pantry_staple = changes["is_pantry_staple"]
    session.add(product)
    session.flush()
    if pantry_changed:
        # Pantry staples are excluded from generated lists: regenerate weeks that use it.
        week_ids = set(
            session.exec(
                select(WeekPlanRecipe.week_plan_id)
                .join(RecipeIngredient, col(RecipeIngredient.recipe_id) == WeekPlanRecipe.recipe_id)
                .where(RecipeIngredient.product_id == product.id)
            )
        )
        for week_id in week_ids:
            sync_recipe_items(session, week_id)
    session.commit()
    publish(session, "products")
    publish(session, "week")
    return product_out(product)


@router.post("/products/{product_id}/merge")
def merge_product(
    product_id: int, body: ProductMergeIn, session: DbSession, _user: CurrentUser
) -> ProductOut:
    try:
        target, _weeks = merge_products(session, product_id, body.target_id)
    except ValueError as exc:
        code = status.HTTP_404_NOT_FOUND if "not found" in str(exc) else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(code, str(exc)) from exc
    session.commit()
    publish(session, "products")
    publish(session, "recipes")
    publish(session, "recurring")
    publish(session, "week")
    return product_out(target)


@router.get("/aisles")
def list_aisles(session: DbSession, _user: CurrentUser) -> list[str]:
    used = {a for a in session.exec(select(Product.aisle).distinct()) if a}
    return DEFAULT_AISLES + sorted(used - set(DEFAULT_AISLES))

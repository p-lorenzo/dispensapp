from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from sqlmodel import col, func, or_, select

from ..config import get_settings
from ..events import publish
from ..models import (
    DinderVote,
    Module,
    Product,
    Recipe,
    RecipeIngredient,
    RecipeKind,
    RecipeStatus,
    WeekPlanRecipe,
)
from ..services import catalog, planning
from ..tenancy import module_on
from ..units import format_qty
from .deps import CurrentUser, DbSession, check_module
from .schemas import IngredientOut, RecipeIn, RecipeOut, RecipeSummary

router = APIRouter(tags=["recipes"])


def image_url(recipe: Recipe) -> str | None:
    return f"/api/images/{recipe.image_path}" if recipe.image_path else None


def summary(recipe: Recipe, last_planned: date | None) -> RecipeSummary:
    return RecipeSummary(
        id=recipe.id,
        kind=recipe.kind,
        title=recipe.title,
        source_type=recipe.source_type,
        source_url=recipe.source_url,
        image_url=image_url(recipe),
        prep_minutes=recipe.prep_minutes,
        servings=recipe.servings,
        tags=recipe.tags,
        status=recipe.status,
        is_side=recipe.is_side,
        last_planned=last_planned,
    )


def _last_planned(session: DbSession, recipe_id: int) -> date | None:
    sub = catalog.last_planned_subquery()
    return session.exec(select(sub.c.last_planned).where(sub.c.recipe_id == recipe_id)).first()


def recipe_out(session: DbSession, recipe: Recipe) -> RecipeOut:
    ingredients = [
        IngredientOut(
            product_id=product.id,
            name=product.label,
            aisle=product.aisle,
            is_pantry_staple=product.is_pantry_staple,
            qty=ing.qty,
            unit=ing.unit,
            note=ing.note,
            raw_text=ing.raw_text,
            display_qty=format_qty(ing.qty, ing.unit),
        )
        for ing, product in catalog.recipe_ingredients(session, recipe.id)
    ]
    return RecipeOut(
        **summary(recipe, _last_planned(session, recipe.id)).model_dump(),
        steps_md=recipe.steps_md,
        notes=recipe.notes,
        ingredients=ingredients,
        created_at=recipe.created_at,
        updated_at=recipe.updated_at,
    )


def recipe_data(body: RecipeIn) -> catalog.RecipeData:
    return catalog.RecipeData(
        title=body.title,
        kind=body.kind,
        source_type=body.source_type,
        source_url=body.source_url,
        servings=body.servings,
        prep_minutes=body.prep_minutes,
        steps_md=body.steps_md,
        notes=body.notes,
        tags=body.tags,
        status=body.status,
        is_side=body.is_side,
        ingredients=[catalog.IngredientData(**i.model_dump()) for i in body.ingredients],
    )


def _check_kind(session: DbSession, kind: RecipeKind) -> None:
    if kind == RecipeKind.pet:
        check_module(session, Module.pets)


def get_recipe_or_404(session: DbSession, recipe_id: int) -> Recipe:
    recipe = session.get(Recipe, recipe_id)
    if recipe is None or (recipe.kind == RecipeKind.pet and not module_on(session, Module.pets)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "recipe not found")
    return recipe


def _attach_remote_image(recipe: Recipe, url: str | None) -> None:
    if not url:
        return
    try:
        name = catalog.fetch_image(url)
    except Exception:  # noqa: BLE001 - a missing photo must not block saving a recipe
        return
    catalog.delete_image(recipe.image_path)
    recipe.image_path = name


def _resync_weeks(session: DbSession, recipe_id: int) -> list[int]:
    week_ids = planning.weeks_using_recipe(session, recipe_id)
    for week_id in week_ids:
        planning.sync_recipe_items(session, week_id)
    return week_ids


@router.get("/api/recipes")
def list_recipes(
    session: DbSession,
    _user: CurrentUser,
    kind: RecipeKind = RecipeKind.human,
    q: str | None = None,
    tag: Annotated[list[str] | None, Query()] = None,
    status_: Annotated[RecipeStatus | None, Query(alias="status")] = RecipeStatus.ready,
    not_planned_weeks: Annotated[int | None, Query(ge=1)] = None,
    sort: Annotated[str, Query(pattern="^(recent|title|least_recent_planned)$")] = "recent",
) -> list[RecipeSummary]:
    _check_kind(session, kind)
    sub = catalog.last_planned_subquery()
    stmt = (
        select(Recipe, sub.c.last_planned)
        .outerjoin(sub, sub.c.recipe_id == Recipe.id)
        .where(Recipe.kind == kind)
    )
    if status_:
        stmt = stmt.where(Recipe.status == status_)
    if q:
        like = f"%{q.strip().lower()}%"
        ingredient_match = (
            select(RecipeIngredient.recipe_id)
            .join(Product, col(Product.id) == RecipeIngredient.product_id)
            .where(col(Product.name).like(like))
        )
        stmt = stmt.where(or_(func.lower(Recipe.title).like(like), col(Recipe.id).in_(ingredient_match)))
    if not_planned_weeks:
        cutoff = date.today() - timedelta(weeks=not_planned_weeks)
        stmt = stmt.where(or_(sub.c.last_planned.is_(None), sub.c.last_planned < cutoff))
    if sort == "title":
        stmt = stmt.order_by(func.lower(Recipe.title))
    elif sort == "least_recent_planned":
        stmt = stmt.order_by(sub.c.last_planned.is_not(None), sub.c.last_planned, func.lower(Recipe.title))
    else:
        stmt = stmt.order_by(col(Recipe.created_at).desc())
    rows = session.exec(stmt).all()
    wanted = {t.lower() for t in tag or []}
    return [summary(r, last) for r, last in rows if wanted <= set(r.tags)]


@router.get("/api/recipes/lookup")
def lookup_by_url(url: str, session: DbSession, _user: CurrentUser) -> RecipeSummary:
    """Lets import agents skip links that are already in the catalog."""
    recipe = catalog.find_recipe_by_url(session, url)
    if recipe is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return summary(recipe, _last_planned(session, recipe.id))


@router.get("/api/recipes/{recipe_id}")
def get_recipe(recipe_id: int, session: DbSession, _user: CurrentUser) -> RecipeOut:
    return recipe_out(session, get_recipe_or_404(session, recipe_id))


@router.post("/api/recipes", status_code=status.HTTP_201_CREATED, responses={409: {}})
def create_recipe(body: RecipeIn, session: DbSession, user: CurrentUser):
    _check_kind(session, body.kind)
    if body.source_url and (existing := catalog.find_recipe_by_url(session, body.source_url)):
        return JSONResponse(
            {"detail": "recipe with this source_url already exists", "id": existing.id},
            status_code=status.HTTP_409_CONFLICT,
        )
    recipe = Recipe(title=body.title, created_by_id=user.id)
    catalog.apply_recipe(session, recipe, recipe_data(body))
    _attach_remote_image(recipe, body.image_url)
    session.commit()
    publish(session, "recipes")
    return recipe_out(session, recipe)


@router.put("/api/recipes/{recipe_id}")
def update_recipe(recipe_id: int, body: RecipeIn, session: DbSession, _user: CurrentUser) -> RecipeOut:
    _check_kind(session, body.kind)
    recipe = get_recipe_or_404(session, recipe_id)
    other = catalog.find_recipe_by_url(session, body.source_url) if body.source_url else None
    if other and other.id != recipe.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "another recipe has this source_url")
    catalog.apply_recipe(session, recipe, recipe_data(body))
    _attach_remote_image(recipe, body.image_url)
    week_ids = _resync_weeks(session, recipe.id)
    session.commit()
    publish(session, "recipes")
    for week_id in week_ids:
        publish(session, "week", week_id=week_id)
    return recipe_out(session, recipe)


@router.delete("/api/recipes/{recipe_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recipe(recipe_id: int, session: DbSession, _user: CurrentUser) -> None:
    recipe = get_recipe_or_404(session, recipe_id)
    week_ids = planning.weeks_using_recipe(session, recipe_id)
    for entry in session.exec(select(WeekPlanRecipe).where(WeekPlanRecipe.recipe_id == recipe_id)):
        session.delete(entry)
    votes_deleted = False
    for vote in session.exec(select(DinderVote).where(DinderVote.recipe_id == recipe_id)):
        session.delete(vote)
        votes_deleted = True
    for ing in session.exec(select(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe_id)):
        session.delete(ing)
    # No ORM relationships are mapped, so flush children before the parent row.
    session.flush()
    image = recipe.image_path
    session.delete(recipe)
    session.flush()
    for week_id in week_ids:
        planning.sync_recipe_items(session, week_id)
    session.commit()
    catalog.delete_image(image)
    publish(session, "recipes")
    for week_id in week_ids:
        publish(session, "week", week_id=week_id)
    if votes_deleted or week_ids:
        publish(session, "dinder")


@router.post("/api/recipes/{recipe_id}/image")
async def upload_image(recipe_id: int, file: UploadFile, session: DbSession, _user: CurrentUser) -> RecipeOut:
    recipe = get_recipe_or_404(session, recipe_id)
    data = await file.read(catalog.MAX_IMAGE_BYTES + 1)
    try:
        name = catalog.store_image(data, file.content_type, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    catalog.delete_image(recipe.image_path)
    recipe.image_path = name
    session.add(recipe)
    session.commit()
    publish(session, "recipes")
    return recipe_out(session, recipe)


@router.get("/api/tags")
def list_tags(session: DbSession, _user: CurrentUser, kind: RecipeKind = RecipeKind.human) -> list[str]:
    _check_kind(session, kind)
    return catalog.all_tags(session, kind=kind)


@router.get("/api/images/{name}")
def get_image(name: str, session: DbSession, _user: CurrentUser) -> FileResponse:
    # Photos are served only through a recipe of the household.
    if session.exec(select(Recipe.id).where(Recipe.image_path == name)).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
    images = get_settings().images_dir.resolve()
    path = (images / name).resolve()
    if path.parent != images or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})

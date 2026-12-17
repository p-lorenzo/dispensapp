"""Cross-household operations, reserved to the admin endpoints."""

import json
import shutil
import uuid
import zipfile
from pathlib import Path

from sqlalchemy import delete, or_, update
from sqlmodel import Session, col, func, select

from ..config import get_settings
from ..models import (
    AccessLink,
    AuthSession,
    DinderSession,
    DinderVote,
    Household,
    ImportJob,
    Product,
    Recipe,
    RecipeIngredient,
    RecipeKind,
    RecipeStatus,
    RecurringItem,
    ShoppingItem,
    User,
    WeekPlan,
    WeekPlanRecipe,
)
from ..tenancy import HOUSEHOLD_TABLES, enter_household, owned_ids
from . import catalog


def counts(session: Session, model: type) -> dict[int, int]:
    """Rows per household, for tables with a household_id."""
    household_id = model.__table__.c.household_id
    return dict(session.execute(select(household_id, func.count()).group_by(household_id)).all())


# --- copying recipes ------------------------------------------------------------


def copyable_recipes(session: Session, source: Household) -> list[Recipe]:
    """Reviewed human recipes: drafts and pet recipes are not offered."""
    enter_household(session, source)
    stmt = (
        select(Recipe)
        .where(Recipe.kind == RecipeKind.human, Recipe.status == RecipeStatus.ready)
        .order_by(func.lower(Recipe.title))
    )
    return list(session.exec(stmt).all())


def _copy_image(name: str | None) -> str | None:
    """Each household owns its file, so deleting one copy leaves the other."""
    images = get_settings().images_dir
    if not name or not (images / name).is_file():
        return None
    copy = f"{uuid.uuid4().hex}{Path(name).suffix}"
    shutil.copyfile(images / name, images / copy)
    return copy


def copy_recipes(
    session: Session, source: Household, target: Household, recipe_ids: set[int] | None
) -> tuple[int, int]:
    """Copy recipes (all of them when no ids are given). Returns how many were copied and skipped.

    Recipes the target already has, by link or title, are skipped, so this can be repeated.
    """
    chosen = [
        (
            recipe.image_path,
            catalog.RecipeData(
                title=recipe.title,
                source_type=recipe.source_type,
                source_url=recipe.source_url,
                servings=recipe.servings,
                prep_minutes=recipe.prep_minutes,
                steps_md=recipe.steps_md,
                notes=recipe.notes,
                tags=list(recipe.tags),
                is_side=recipe.is_side,
                ingredients=[
                    catalog.IngredientData(
                        name=product.label,
                        qty=ing.qty,
                        unit=ing.unit,
                        note=ing.note,
                        raw_text=ing.raw_text,
                        aisle=product.aisle,
                    )
                    for ing, product in catalog.recipe_ingredients(session, recipe.id)
                ],
            ),
        )
        for recipe in copyable_recipes(session, source)
        if recipe_ids is None or recipe.id in recipe_ids
    ]

    enter_household(session, target)
    existing = session.exec(select(Recipe.title, Recipe.source_url)).all()
    titles = {title.strip().lower() for title, _ in existing}
    urls = {url for _, url in existing if url}
    copied = 0
    for image, data in chosen:
        title = data.title.strip().lower()
        if title in titles or data.source_url in urls:
            continue
        titles.add(title)
        recipe = catalog.apply_recipe(session, Recipe(title=data.title), data)
        recipe.image_path = _copy_image(image)
        session.add(recipe)
        copied += 1
    session.flush()
    return copied, len(chosen) - copied


# --- export ---------------------------------------------------------------------


def export_household(session: Session, household: Household, path: Path) -> None:
    """Write a ZIP with everything the household owns: data.json plus the photos."""
    enter_household(session, household)
    members = session.exec(select(User).where(User.household_id == household.id)).all()
    data: dict[str, object] = {
        "household": household.model_dump(mode="json"),
        "members": [u.model_dump(mode="json", include={"id", "username", "display_name"}) for u in members],
    }
    for model in HOUSEHOLD_TABLES:
        data[model.__tablename__] = [row.model_dump(mode="json") for row in session.exec(select(model))]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2))
        for name in session.exec(select(Recipe.image_path).where(col(Recipe.image_path).is_not(None))):
            file = get_settings().images_dir / name
            if file.is_file():
                archive.write(file, f"images/{name}", zipfile.ZIP_STORED)


# --- deletion -------------------------------------------------------------------


def delete_household(session: Session, household_id: int) -> list[str]:
    """Delete a household, its accounts and its data. Returns the photos to remove after the commit."""
    tables = {m: m.__table__ for m in (*HOUSEHOLD_TABLES, User, AuthSession, AccessLink, Household)}
    weeks, recipes, products = (owned_ids(m, household_id) for m in (WeekPlan, Recipe, Product))
    user = tables[User]
    users = select(user.c.id).where(user.c.household_id == household_id)

    recipe = tables[Recipe]
    images = session.execute(
        select(recipe.c.image_path).where(
            recipe.c.household_id == household_id, recipe.c.image_path.is_not(None)
        )
    ).scalars()
    images = list(images)

    # Accounts that were moved here may still appear in the history of their previous household.
    for model, column in (
        (Recipe, "created_by_id"),
        (ImportJob, "created_by_id"),
        (WeekPlanRecipe, "added_by_id"),
        (ShoppingItem, "checked_by_id"),
    ):
        table = tables[model]
        session.execute(update(table).where(table.c[column].in_(users)).values({column: None}))

    swipes = tables[DinderSession]
    doomed_swipes = or_(swipes.c.week_plan_id.in_(weeks), swipes.c.user_id.in_(users))
    votes = tables[DinderVote]
    session.execute(delete(votes).where(votes.c.session_id.in_(select(swipes.c.id).where(doomed_swipes))))
    session.execute(delete(swipes).where(doomed_swipes))
    for model, column, parents in (
        (ShoppingItem, "week_plan_id", weeks),
        (WeekPlanRecipe, "week_plan_id", weeks),
        (RecipeIngredient, "recipe_id", recipes),
        (RecurringItem, "product_id", products),
        (AuthSession, "user_id", users),
        (AccessLink, "user_id", users),
    ):
        table = tables[model]
        session.execute(delete(table).where(table.c[column].in_(parents)))
    for model in (ImportJob, Recipe, Product, WeekPlan, User):
        table = tables[model]
        session.execute(delete(table).where(table.c.household_id == household_id))
    household = tables[Household]
    session.execute(delete(household).where(household.c.id == household_id))
    return images

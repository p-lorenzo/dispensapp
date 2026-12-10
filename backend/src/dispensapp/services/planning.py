"""Weekly plans and the shopping lists derived from them."""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from ..models import (
    ItemSource,
    Product,
    Recipe,
    RecipeIngredient,
    RecipeKind,
    RecurringItem,
    RecurringMode,
    ShoppingItem,
    WeekPlan,
    WeekPlanRecipe,
    utcnow,
)
from ..units import parse_quick_add, round_for_shopping, to_base
from .catalog import get_or_create_product


def week_start_for(day: date) -> date:
    return day - timedelta(days=day.weekday())


def active_week_start(today: date) -> date:
    """The week being planned or shopped for.

    Planning happens on Sunday/Monday, so on Sunday the active week is the next one.
    """
    start = week_start_for(today)
    return start + timedelta(days=7) if today.weekday() == 6 else start


def get_or_create_week(session: Session, week_start: date) -> WeekPlan:
    week_start = week_start_for(week_start)
    week = session.exec(select(WeekPlan).where(WeekPlan.week_start == week_start)).first()
    if week:
        return week
    week = WeekPlan(week_start=week_start)
    session.add(week)
    try:
        session.flush()
    except IntegrityError:
        # The other phone created it at the same moment.
        session.rollback()
        return session.exec(select(WeekPlan).where(WeekPlan.week_start == week_start)).one()
    _seed_week(session, week)
    session.commit()
    session.refresh(week)
    return week


def _seed_week(session: Session, week: WeekPlan) -> None:
    for rec in session.exec(select(RecurringItem).where(RecurringItem.mode == RecurringMode.auto)):
        session.add(
            ShoppingItem(
                week_plan_id=week.id,
                product_id=rec.product_id,
                qty=rec.qty,
                unit=rec.unit,
                source=ItemSource.recurring,
            )
        )
    previous = session.exec(
        select(WeekPlan)
        .where(WeekPlan.week_start < week.week_start)
        .order_by(col(WeekPlan.week_start).desc())
    ).first()
    if previous:
        leftovers = session.exec(
            select(ShoppingItem).where(
                ShoppingItem.week_plan_id == previous.id,
                ShoppingItem.source == ItemSource.manual,
                col(ShoppingItem.checked).is_(False),
            )
        )
        for item in leftovers:
            session.add(
                ShoppingItem(
                    week_plan_id=week.id,
                    product_id=item.product_id,
                    qty=item.qty,
                    unit=item.unit,
                    source=ItemSource.manual,
                )
            )
    session.flush()


# --- recipe-derived items ------------------------------------------------------


@dataclass
class _Line:
    qty: float | None = None
    recipe_ids: list[int] = field(default_factory=list)


def _plan_rows(session: Session, week_id: int):
    stmt = (
        select(WeekPlanRecipe, Recipe, RecipeIngredient, Product)
        .join(Recipe, col(Recipe.id) == WeekPlanRecipe.recipe_id)
        .join(RecipeIngredient, col(RecipeIngredient.recipe_id) == Recipe.id)
        .join(Product, col(Product.id) == RecipeIngredient.product_id)
        .where(WeekPlanRecipe.week_plan_id == week_id)
        .order_by(col(WeekPlanRecipe.added_at), col(RecipeIngredient.position))
    )
    return session.exec(stmt).all()


def compute_recipe_lines(session: Session, week_id: int) -> dict[tuple[int, str | None, bool], _Line]:
    lines: dict[tuple[int, str | None, bool], _Line] = {}
    for entry, recipe, ing, product in _plan_rows(session, week_id):
        if product.is_pantry_staple:
            continue
        qty, unit = to_base(ing.qty, ing.unit)
        for_pets = recipe.kind == RecipeKind.pet
        if qty is not None:
            if for_pets:
                # Pet recipes are authored per day (default base = 1 day);
                # entry.servings represents the number of days planned for the week.
                qty *= entry.servings / (recipe.servings or 1)
            elif recipe.servings:
                qty *= entry.servings / recipe.servings
        line = lines.setdefault((product.id, unit, for_pets), _Line())
        if qty is not None:
            line.qty = (line.qty or 0) + qty
        if recipe.id not in line.recipe_ids:
            line.recipe_ids.append(recipe.id)
    return lines


def sync_recipe_items(session: Session, week_id: int) -> None:
    """Bring recipe-sourced rows in line with the plan, keeping checked state.

    Rows are matched on (product, base unit, for_pets) so pet ingredients stay
    separate from human ones. A checked row whose quantity grows is unchecked
    again: what was bought no longer covers the plan.
    """
    lines = compute_recipe_lines(session, week_id)
    for line_key, line in lines.items():
        line.qty = round_for_shopping(line.qty, line_key[1])
    existing = session.exec(
        select(ShoppingItem).where(
            ShoppingItem.week_plan_id == week_id, ShoppingItem.source == ItemSource.recipe
        )
    ).all()
    now = utcnow()
    for item in existing:
        line = lines.pop((item.product_id, item.unit, item.for_pets), None)
        if line is None:
            session.delete(item)
            continue
        grew = (line.qty or 0) > (item.qty or 0) + 1e-9
        if item.checked and grew:
            item.checked = False
            item.checked_by_id = None
        if item.qty != line.qty or item.recipe_ids != line.recipe_ids:
            item.qty, item.recipe_ids, item.updated_at = line.qty, line.recipe_ids, now
            session.add(item)
    for (product_id, unit, for_pets), line in lines.items():
        session.add(
            ShoppingItem(
                week_plan_id=week_id,
                product_id=product_id,
                qty=line.qty,
                unit=unit,
                source=ItemSource.recipe,
                for_pets=for_pets,
                recipe_ids=line.recipe_ids,
            )
        )
    session.flush()


def pantry_check(session: Session, week_id: int) -> list[tuple[Product, list[int]]]:
    """Pantry staples the plan relies on, so someone can glance at the cupboard."""
    found: dict[int, tuple[Product, list[int]]] = {}
    for _entry, recipe, _ing, product in _plan_rows(session, week_id):
        if product.is_pantry_staple:
            _, ids = found.setdefault(product.id, (product, []))
            if recipe.id not in ids:
                ids.append(recipe.id)
    return sorted(found.values(), key=lambda pair: pair[0].name)


# --- plan mutations -------------------------------------------------------------


def household_servings(servings: int, household: int) -> int:
    """Round up to whole household meals: planning is always for everyone at home."""
    household = max(household, 1)
    return max(1, math.ceil(servings / household)) * household


def unit_servings(recipe: Recipe, household: int) -> int:
    """Servings in one plan unit: a day for pet recipes, a household meal for human ones."""
    return 1 if recipe.kind == RecipeKind.pet else max(household, 1)


def plan_units(entry: WeekPlanRecipe, recipe: Recipe, household: int) -> int:
    return max(1, math.ceil(entry.servings / unit_servings(recipe, household)))


def set_cooked_units(entry: WeekPlanRecipe, recipe: Recipe, cooked_units: int, household: int) -> None:
    """Record how many plan units are prepared, clamped to what is planned."""
    units = plan_units(entry, recipe, household)
    entry.cooked_units = min(max(cooked_units, 0), units)
    entry.cooked = entry.cooked_units >= units


def add_recipe_to_week(
    session: Session,
    week: WeekPlan,
    recipe: Recipe,
    servings: int | None,
    user_id: int | None,
    household: int,
) -> WeekPlanRecipe:
    entry = session.exec(
        select(WeekPlanRecipe).where(
            WeekPlanRecipe.week_plan_id == week.id, WeekPlanRecipe.recipe_id == recipe.id
        )
    ).first()
    is_pet = recipe.kind == RecipeKind.pet
    if entry is None:
        initial_servings = (
            servings or recipe.servings or 1
            if is_pet
            else household_servings(servings or household, household)
        )
        entry = WeekPlanRecipe(
            week_plan_id=week.id,
            recipe_id=recipe.id,
            servings=initial_servings,
            added_by_id=user_id,
        )
        session.add(entry)
    elif servings:
        entry.servings = servings if is_pet else household_servings(servings, household)
        set_cooked_units(entry, recipe, entry.cooked_units, household)
    session.flush()
    sync_recipe_items(session, week.id)
    return entry


def remove_recipe_from_week(session: Session, week: WeekPlan, recipe_id: int) -> bool:
    entry = session.exec(
        select(WeekPlanRecipe).where(
            WeekPlanRecipe.week_plan_id == week.id, WeekPlanRecipe.recipe_id == recipe_id
        )
    ).first()
    if entry is None:
        return False
    session.delete(entry)
    session.flush()
    sync_recipe_items(session, week.id)
    return True


def weeks_using_recipe(session: Session, recipe_id: int) -> list[int]:
    return list(
        session.exec(select(WeekPlanRecipe.week_plan_id).where(WeekPlanRecipe.recipe_id == recipe_id))
    )


# --- manual items ----------------------------------------------------------------


def add_manual_item(
    session: Session,
    week: WeekPlan,
    *,
    text: str | None = None,
    name: str | None = None,
    qty: float | None = None,
    unit: str | None = None,
    aisle: str | None = None,
    source: ItemSource = ItemSource.manual,
) -> ShoppingItem:
    if text is not None:
        qty, unit, name = parse_quick_add(text)
    if not name:
        raise ValueError("empty item")
    product = get_or_create_product(session, name, aisle)
    qty, unit = to_base(qty, unit)
    # Merge into an open non-recipe row for the same product, so "latte" twice means 2.
    match = session.exec(
        select(ShoppingItem).where(
            ShoppingItem.week_plan_id == week.id,
            ShoppingItem.product_id == product.id,
            ShoppingItem.unit == unit if unit is not None else col(ShoppingItem.unit).is_(None),
            ShoppingItem.source != ItemSource.recipe,
            col(ShoppingItem.checked).is_(False),
        )
    ).first()
    if match:
        # A missing quantity counts as one piece: "latte" added twice means 2.
        match.qty = (match.qty or 1) + (qty or 1)
        match.updated_at = utcnow()
        session.add(match)
        session.flush()
        return match
    item = ShoppingItem(
        week_plan_id=week.id,
        product_id=product.id,
        qty=qty,
        unit=unit,
        source=source,
    )
    session.add(item)
    session.flush()
    return item


def set_checked(item: ShoppingItem, checked: bool, user_id: int | None, at: datetime | None = None) -> bool:
    """Apply a check toggle unless a newer change already won. Returns True if applied."""
    if at is not None and at < item.updated_at:
        return False
    item.checked = checked
    item.checked_by_id = user_id if checked else None
    item.updated_at = at or utcnow()
    return True


def suggestions(session: Session, week_id: int) -> list[tuple[RecurringItem, Product]]:
    present = set(session.exec(select(ShoppingItem.product_id).where(ShoppingItem.week_plan_id == week_id)))
    rows = session.exec(
        select(RecurringItem, Product)
        .join(Product, col(Product.id) == RecurringItem.product_id)
        .where(RecurringItem.mode == RecurringMode.suggest)
        .order_by(col(Product.name))
    ).all()
    return [(rec, prod) for rec, prod in rows if prod.id not in present]


def items_by_aisle(session: Session, week_id: int) -> dict[str | None, list[tuple[ShoppingItem, Product]]]:
    rows = session.exec(
        select(ShoppingItem, Product)
        .join(Product, col(Product.id) == ShoppingItem.product_id)
        .where(ShoppingItem.week_plan_id == week_id)
        .order_by(col(Product.name), col(ShoppingItem.id))
    ).all()
    grouped: dict[str | None, list[tuple[ShoppingItem, Product]]] = defaultdict(list)
    for item, product in rows:
        grouped[product.aisle].append((item, product))
    return grouped

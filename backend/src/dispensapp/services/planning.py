"""Weekly plans and the shopping lists derived from them."""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlmodel import Session, col, select

from ..models import (
    ItemSource,
    Module,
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
from ..tenancy import module_on
from ..units import parse_quick_add, round_for_shopping, to_base
from .catalog import get_or_create_product


def get_or_create_active_week(session: Session) -> WeekPlan:
    """Return the single open cycle, creating one if none exists yet."""
    week = session.exec(
        select(WeekPlan)
        .where(col(WeekPlan.closed_at).is_(None))
        .order_by(col(WeekPlan.id).desc())
    ).first()
    if week:
        return week
    week = WeekPlan(week_start=date.today())
    session.add(week)
    session.flush()
    _seed_week(session, week)
    session.commit()
    session.refresh(week)
    return week


def close_active_week(session: Session) -> WeekPlan:
    """Archive all open cycles and immediately open a fresh empty cycle."""
    now = utcnow()
    for open_week in session.exec(select(WeekPlan).where(col(WeekPlan.closed_at).is_(None))).all():
        open_week.closed_at = now
        session.add(open_week)
    new_week = WeekPlan(week_start=date.today())
    session.add(new_week)
    session.flush()
    _seed_week(session, new_week)
    return new_week


def _seed_week(session: Session, week: WeekPlan) -> None:
    """Pre-populate a newly opened cycle with auto recurring items only."""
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
    session.flush()


# --- recipe-derived items ------------------------------------------------------


def _unit_sort_key(unit: str | None) -> tuple[int, str]:
    if unit is None:
        return (0, "")
    if unit == "g":
        return (1, unit)
    if unit == "ml":
        return (2, unit)
    return (3, unit)


@dataclass
class _ProductLine:
    # unit (None for bare piece counts) -> summed positive quantity
    units: dict[str | None, float] = field(default_factory=dict)
    has_unquantified: bool = False
    recipe_ids: list[int] = field(default_factory=list)

    def to_amounts(self) -> list[dict[str, float | str | None]]:
        out: list[dict[str, float | str | None]] = [
            {"qty": round_for_shopping(self.units[u], u), "unit": u}
            for u in sorted(self.units, key=_unit_sort_key)
        ]
        if self.has_unquantified:
            out.append({"qty": None, "unit": None})
        return out


def _plan_rows(session: Session, week_id: int):
    stmt = (
        select(WeekPlanRecipe, Recipe, RecipeIngredient, Product)
        .join(Recipe, col(Recipe.id) == WeekPlanRecipe.recipe_id)
        .join(RecipeIngredient, col(RecipeIngredient.recipe_id) == Recipe.id)
        .join(Product, col(Product.id) == RecipeIngredient.product_id)
        .where(WeekPlanRecipe.week_plan_id == week_id)
        .order_by(col(WeekPlanRecipe.added_at), col(RecipeIngredient.position))
    )
    # With the module off, pet recipes stay planned but out of the open list. Past weeks keep theirs.
    if not module_on(session, Module.pets) and session.get(WeekPlan, week_id).closed_at is None:
        stmt = stmt.where(Recipe.kind != RecipeKind.pet)
    return session.exec(stmt).all()


def compute_recipe_lines(session: Session, week_id: int) -> dict[tuple[int, bool], _ProductLine]:
    lines: dict[tuple[int, bool], _ProductLine] = {}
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
        line = lines.setdefault((product.id, for_pets), _ProductLine())
        if qty is not None:
            line.units[unit] = line.units.get(unit, 0.0) + qty
        elif unit is not None:
            line.units.setdefault(unit, 0.0)
        else:
            line.has_unquantified = True
        if recipe.id not in line.recipe_ids:
            line.recipe_ids.append(recipe.id)
    return lines


def _existing_amounts(item: ShoppingItem) -> list[dict[str, float | str | None]]:
    if item.amounts:
        return list(item.amounts)
    return [{"qty": item.qty, "unit": item.unit}]


def _amounts_grew(
    old_amounts: list[dict[str, float | str | None]],
    new_amounts: list[dict[str, float | str | None]],
) -> bool:
    old_qty: dict[str | None, float] = {}
    old_unquantified = False
    for a in old_amounts:
        q, u = a.get("qty"), a.get("unit")
        if q is None and u is None:
            old_unquantified = True
        else:
            old_qty[u] = old_qty.get(u, 0.0) + float(q or 0.0)
    for a in new_amounts:
        q, u = a.get("qty"), a.get("unit")
        if q is None and u is None:
            if not old_unquantified:
                return True
        else:
            if u not in old_qty or float(q or 0.0) > old_qty[u] + 1e-9:
                return True
    return False


def sync_recipe_items(session: Session, week_id: int) -> None:
    """Bring recipe-sourced rows in line with the plan, keeping checked state.

    Rows are matched on (product, for_pets) so each product has one checkbox on
    the shopping list (combining incompatible units like '4 + 30 g'), while pet
    ingredients stay separate from human ones. A checked row whose quantity grows
    is unchecked again: what was bought no longer covers the plan.
    """
    lines = compute_recipe_lines(session, week_id)
    existing = session.exec(
        select(ShoppingItem)
        .where(ShoppingItem.week_plan_id == week_id, ShoppingItem.source == ItemSource.recipe)
        .order_by(col(ShoppingItem.id))
    ).all()
    grouped_existing: dict[tuple[int, bool], list[ShoppingItem]] = defaultdict(list)
    for item in existing:
        grouped_existing[(item.product_id, item.for_pets)].append(item)

    now = utcnow()
    for key, group in grouped_existing.items():
        line = lines.pop(key, None)
        if line is None:
            for item in group:
                session.delete(item)
            continue
        # Consolidate any legacy split-unit rows into the first survivor row.
        survivor, extras = group[0], group[1:]
        old_amounts = [a for it in group for a in _existing_amounts(it)]
        was_checked = all(it.checked for it in group)
        for extra in extras:
            session.delete(extra)

        new_amounts = line.to_amounts()
        primary_qty = new_amounts[0]["qty"] if new_amounts else None
        primary_unit = new_amounts[0]["unit"] if new_amounts else None
        grew = _amounts_grew(old_amounts, new_amounts)
        if was_checked and grew:
            survivor.checked = False
            survivor.checked_by_id = None
        else:
            survivor.checked = was_checked
        if (
            survivor.qty != primary_qty
            or survivor.unit != primary_unit
            or survivor.amounts != new_amounts
            or survivor.recipe_ids != line.recipe_ids
            or extras
        ):
            survivor.qty = primary_qty
            survivor.unit = primary_unit
            survivor.amounts = new_amounts
            survivor.recipe_ids = line.recipe_ids
            survivor.updated_at = now
            session.add(survivor)

    for (product_id, for_pets), line in lines.items():
        new_amounts = line.to_amounts()
        primary_qty = new_amounts[0]["qty"] if new_amounts else None
        primary_unit = new_amounts[0]["unit"] if new_amounts else None
        session.add(
            ShoppingItem(
                week_plan_id=week_id,
                product_id=product_id,
                qty=primary_qty,
                unit=primary_unit,
                amounts=new_amounts,
                source=ItemSource.recipe,
                for_pets=for_pets,
                recipe_ids=line.recipe_ids,
            )
        )
    session.flush()


def merge_products(session: Session, source_id: int, target_id: int) -> tuple[Product, list[int]]:
    """Merge source product into target product across recipes, recurring items and lists."""
    if source_id == target_id:
        raise ValueError("cannot merge a product into itself")
    source = session.get(Product, source_id)
    target = session.get(Product, target_id)
    if source is None or target is None:
        raise ValueError("product not found")

    if not target.aisle and source.aisle:
        target.aisle = source.aisle
        session.add(target)

    # Repoint recipe ingredients.
    for ing in session.exec(select(RecipeIngredient).where(RecipeIngredient.product_id == source_id)).all():
        ing.product_id = target_id
        session.add(ing)

    # Repoint or deduplicate recurring item.
    src_rec = session.exec(select(RecurringItem).where(RecurringItem.product_id == source_id)).first()
    if src_rec is not None:
        tgt_rec = session.exec(select(RecurringItem).where(RecurringItem.product_id == target_id)).first()
        if tgt_rec is None:
            src_rec.product_id = target_id
            session.add(src_rec)
        else:
            session.delete(src_rec)

    # Repoint shopping items and collect affected weeks to re-sync recipe aggregations.
    affected_weeks: set[int] = set(
        session.exec(
            select(WeekPlanRecipe.week_plan_id)
            .join(RecipeIngredient, col(RecipeIngredient.recipe_id) == WeekPlanRecipe.recipe_id)
            .where(col(RecipeIngredient.product_id).in_([source_id, target_id]))
        ).all()
    )
    for item in session.exec(select(ShoppingItem).where(ShoppingItem.product_id == source_id)).all():
        affected_weeks.add(item.week_plan_id)
        if item.source != ItemSource.recipe and not item.checked:
            existing_manual = session.exec(
                select(ShoppingItem).where(
                    ShoppingItem.week_plan_id == item.week_plan_id,
                    ShoppingItem.product_id == target_id,
                    ShoppingItem.unit == item.unit
                    if item.unit is not None
                    else col(ShoppingItem.unit).is_(None),
                    ShoppingItem.source != ItemSource.recipe,
                    col(ShoppingItem.checked).is_(False),
                )
            ).first()
            if existing_manual is not None:
                existing_manual.qty = (existing_manual.qty or 1) + (item.qty or 1)
                existing_manual.updated_at = utcnow()
                session.add(existing_manual)
                session.delete(item)
                continue
        item.product_id = target_id
        session.add(item)

    session.flush()
    session.delete(source)
    session.flush()

    for week_id in sorted(affected_weeks):
        sync_recipe_items(session, week_id)
    return target, sorted(affected_weeks)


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

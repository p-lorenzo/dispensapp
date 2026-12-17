"""Weekly plan, shopping list and recurring items."""

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import col, func, select

from ..events import publish
from ..models import (
    ItemSource,
    Module,
    Product,
    Recipe,
    RecipeKind,
    RecurringItem,
    RecurringMode,
    ShoppingItem,
    User,
    WeekPlan,
    WeekPlanRecipe,
)
from ..services import catalog, planning
from ..tenancy import current_household, module_on
from ..units import format_amounts, format_qty, to_base
from .deps import CurrentUser, DbSession
from .recipes import get_recipe_or_404, summary
from .schemas import (
    ItemIn,
    ItemPatch,
    PantryCheckOut,
    PlanEntryIn,
    PlanEntryOut,
    PlanEntryPatch,
    RecipeRef,
    RecurringIn,
    RecurringOut,
    RecurringPatch,
    ShoppingItemOut,
    ShoppingOut,
    ShoppingSection,
    SuggestionOut,
    WeekBrief,
    WeekOut,
)

router = APIRouter(prefix="/api", tags=["planning"])

UNASSIGNED_AISLE = "Da classificare"


def _week(session: DbSession, week_id: int) -> WeekPlan:
    week = session.get(WeekPlan, week_id)
    if week is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "week not found")
    return week


def _user_names(session: DbSession) -> dict[int, str]:
    # Not limited to current members: whoever moved away still signs what they did here.
    return {u.id: u.display_name for u in session.exec(select(User))}


def week_out(session: DbSession, week: WeekPlan) -> WeekOut:
    sub = catalog.last_planned_subquery()
    rows = session.exec(
        select(WeekPlanRecipe, Recipe, sub.c.last_planned)
        .join(Recipe, col(Recipe.id) == WeekPlanRecipe.recipe_id)
        .outerjoin(sub, sub.c.recipe_id == Recipe.id)
        .where(WeekPlanRecipe.week_plan_id == week.id)
        .order_by(col(WeekPlanRecipe.cooked), col(WeekPlanRecipe.added_at))
    ).all()
    pets = module_on(session, Module.pets)
    names = _user_names(session)
    household = current_household(session).servings
    open_items = session.exec(
        select(func.count())
        .select_from(ShoppingItem)
        .where(ShoppingItem.week_plan_id == week.id, col(ShoppingItem.checked).is_(False))
    ).one()
    return WeekOut(
        id=week.id,
        week_start=week.week_start,
        closed_at=week.closed_at,
        is_active=week.closed_at is None,
        entries=[
            PlanEntryOut(
                recipe=summary(recipe, last),
                servings=entry.servings,
                units=planning.plan_units(entry, recipe, household),
                cooked_units=entry.cooked_units,
                cooked=entry.cooked,
                added_by=names.get(entry.added_by_id),
            )
            for entry, recipe, last in rows
            if pets or recipe.kind != RecipeKind.pet
        ],
        open_items=open_items,
        household_servings=current_household(session).servings,
    )


# --- weeks ------------------------------------------------------------------------


@router.get("/weeks")
def list_weeks(
    session: DbSession, _user: CurrentUser, limit: Annotated[int, Query(ge=1, le=104)] = 12
) -> list[WeekBrief]:
    counts = (
        select(WeekPlanRecipe.week_plan_id, func.count().label("n"))
        .group_by(col(WeekPlanRecipe.week_plan_id))
        .subquery()
    )
    rows = session.exec(
        select(WeekPlan, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.week_plan_id == WeekPlan.id)
        .order_by(col(WeekPlan.id).desc())
        .limit(limit)
    ).all()
    return [WeekBrief(id=w.id, week_start=w.week_start, closed_at=w.closed_at, recipes=n) for w, n in rows]


@router.get("/weeks/active")
def active_week(session: DbSession, _user: CurrentUser) -> WeekOut:
    week = planning.get_or_create_active_week(session)
    return week_out(session, week)


@router.post("/weeks/active/close")
def close_active_week(session: DbSession, _user: CurrentUser) -> WeekOut:
    new_week = planning.close_active_week(session)
    session.commit()
    session.refresh(new_week)
    publish(session, "week", week_id=new_week.id)
    publish(session, "dinder")
    return week_out(session, new_week)


@router.get("/weeks/{week_id}")
def get_week(week_id: int, session: DbSession, _user: CurrentUser) -> WeekOut:
    return week_out(session, _week(session, week_id))


@router.post("/weeks/{week_id}/recipes")
def add_to_week(week_id: int, body: PlanEntryIn, session: DbSession, user: CurrentUser) -> WeekOut:
    week = _week(session, week_id)
    recipe = get_recipe_or_404(session, body.recipe_id)
    planning.add_recipe_to_week(
        session, week, recipe, body.servings, user.id, current_household(session).servings
    )
    session.commit()
    publish(session, "week", week_id=week.id)
    publish(session, "dinder")
    return week_out(session, week)


@router.patch("/weeks/{week_id}/recipes/{recipe_id}")
def update_week_entry(
    week_id: int, recipe_id: int, body: PlanEntryPatch, session: DbSession, _user: CurrentUser
) -> WeekOut:
    week = _week(session, week_id)
    entry = session.exec(
        select(WeekPlanRecipe).where(
            WeekPlanRecipe.week_plan_id == week_id, WeekPlanRecipe.recipe_id == recipe_id
        )
    ).first()
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "recipe not in this week")
    recipe = session.get(Recipe, recipe_id)
    household = current_household(session).servings
    if body.servings is not None:
        servings = (
            body.servings
            if recipe.kind == RecipeKind.pet
            else planning.household_servings(body.servings, household)
        )
        if servings != entry.servings:
            entry.servings = servings
            session.flush()
            planning.sync_recipe_items(session, week_id)
    cooked_units = entry.cooked_units
    if body.cooked is not None:
        cooked_units = planning.plan_units(entry, recipe, household) if body.cooked else 0
    if body.cooked_units is not None:
        cooked_units = body.cooked_units
    # Also re-clamps after a servings change.
    planning.set_cooked_units(entry, recipe, cooked_units, household)
    session.add(entry)
    session.commit()
    publish(session, "week", week_id=week.id)
    publish(session, "dinder")
    return week_out(session, week)


@router.delete("/weeks/{week_id}/recipes/{recipe_id}")
def remove_from_week(week_id: int, recipe_id: int, session: DbSession, _user: CurrentUser) -> WeekOut:
    week = _week(session, week_id)
    planning.remove_recipe_from_week(session, week, recipe_id)
    session.commit()
    publish(session, "week", week_id=week.id)
    publish(session, "dinder")
    return week_out(session, week)


# --- shopping list ------------------------------------------------------------------


def _item_out(
    item: ShoppingItem,
    product: Product,
    recipe_meta: dict[int, tuple[str, RecipeKind]],
    names: dict[int, str],
) -> ShoppingItemOut:
    return ShoppingItemOut(
        id=item.id,
        product_id=product.id,
        label=product.label,
        aisle=product.aisle,
        qty=item.qty,
        unit=item.unit,
        display_qty=format_amounts(item.amounts, item.qty, item.unit),
        source=item.source,
        for_pets=item.for_pets,
        recipes=[
            RecipeRef(id=rid, title=recipe_meta[rid][0], kind=recipe_meta[rid][1])
            for rid in item.recipe_ids
            if rid in recipe_meta
        ],
        checked=item.checked,
        checked_by=names.get(item.checked_by_id),
        updated_at=item.updated_at,
    )


def _recipe_meta(session: DbSession) -> dict[int, tuple[str, RecipeKind]]:
    rows = session.exec(select(Recipe.id, Recipe.title, Recipe.kind)).all()
    return {rid: (title, kind) for rid, title, kind in rows}


def shopping_out(session: DbSession, week: WeekPlan) -> ShoppingOut:
    recipe_meta, names = _recipe_meta(session), _user_names(session)
    grouped = planning.items_by_aisle(session, week.id)
    sections = [
        ShoppingSection(
            aisle=aisle or UNASSIGNED_AISLE,
            items=sorted(
                (_item_out(i, p, recipe_meta, names) for i, p in grouped[aisle]),
                key=lambda it: (it.checked, it.label.lower(), it.for_pets),
            ),
        )
        for aisle in sorted(grouped, key=catalog.aisle_sort_key)
    ]
    return ShoppingOut(
        week_id=week.id,
        week_start=week.week_start,
        closed_at=week.closed_at,
        sections=sections,
        suggestions=[
            SuggestionOut(
                recurring_id=rec.id,
                product_id=prod.id,
                label=prod.label,
                display_qty=format_qty(rec.qty, rec.unit),
            )
            for rec, prod in planning.suggestions(session, week.id)
        ],
        pantry_check=[
            PantryCheckOut(
                product_id=prod.id,
                label=prod.label,
                recipes=[
                    RecipeRef(id=r, title=recipe_meta[r][0], kind=recipe_meta[r][1])
                    for r in rids
                    if r in recipe_meta
                ],
            )
            for prod, rids in planning.pantry_check(session, week.id)
        ],
    )


@router.get("/weeks/{week_id}/shopping")
def get_shopping(week_id: int, session: DbSession, _user: CurrentUser) -> ShoppingOut:
    return shopping_out(session, _week(session, week_id))


@router.post("/weeks/{week_id}/shopping/items", status_code=status.HTTP_201_CREATED)
def add_item(week_id: int, body: ItemIn, session: DbSession, _user: CurrentUser) -> ShoppingItemOut:
    week = _week(session, week_id)
    try:
        if body.text:
            item = planning.add_manual_item(session, week, text=body.text)
        else:
            item = planning.add_manual_item(session, week, name=body.name, qty=body.qty, unit=body.unit)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    session.commit()
    publish(session, "week", week_id=week.id)
    product = session.get(Product, item.product_id)
    return _item_out(item, product, _recipe_meta(session), _user_names(session))


@router.post("/weeks/{week_id}/shopping/suggestions/{recurring_id}", status_code=status.HTTP_201_CREATED)
def accept_suggestion(
    week_id: int, recurring_id: int, session: DbSession, _user: CurrentUser
) -> ShoppingItemOut:
    week = _week(session, week_id)
    rec = session.get(RecurringItem, recurring_id)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "recurring item not found")
    product = session.get(Product, rec.product_id)
    item = planning.add_manual_item(
        session, week, name=product.name, qty=rec.qty, unit=rec.unit, source=ItemSource.recurring
    )
    session.commit()
    publish(session, "week", week_id=week.id)
    return _item_out(item, product, _recipe_meta(session), _user_names(session))


@router.patch("/shopping/items/{item_id}")
def update_item(item_id: int, body: ItemPatch, session: DbSession, user: CurrentUser) -> ShoppingItemOut:
    item = session.get(ShoppingItem, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "item not found")
    if body.checked is not None:
        at = body.at
        if at is not None:
            # Clients should send an offset; a bare timestamp is taken as UTC.
            at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
        planning.set_checked(item, body.checked, user.id, at)
    if "qty" in body.model_fields_set or "unit" in body.model_fields_set:
        if item.source == ItemSource.recipe:
            raise HTTPException(status.HTTP_409_CONFLICT, "recipe items follow the plan; edit the recipe")
        item.qty, item.unit = to_base(
            body.qty if "qty" in body.model_fields_set else item.qty,
            body.unit if "unit" in body.model_fields_set else item.unit,
        )
    session.add(item)
    session.commit()
    publish(session, "week", week_id=item.week_plan_id)
    product = session.get(Product, item.product_id)
    return _item_out(item, product, _recipe_meta(session), _user_names(session))


@router.delete("/shopping/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: int, session: DbSession, _user: CurrentUser) -> None:
    item = session.get(ShoppingItem, item_id)
    if item is None:
        return
    if item.source == ItemSource.recipe:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "recipe items follow the plan; check it off or remove the recipe"
        )
    week_id = item.week_plan_id
    session.delete(item)
    session.commit()
    publish(session, "week", week_id=week_id)


# --- recurring items ---------------------------------------------------------------


def _recurring_out(rec: RecurringItem, product: Product) -> RecurringOut:
    return RecurringOut(
        id=rec.id,
        product_id=product.id,
        label=product.label,
        aisle=product.aisle,
        qty=rec.qty,
        unit=rec.unit,
        display_qty=format_qty(rec.qty, rec.unit),
        mode=rec.mode,
    )


@router.get("/recurring")
def list_recurring(session: DbSession, _user: CurrentUser) -> list[RecurringOut]:
    rows = session.exec(
        select(RecurringItem, Product)
        .join(Product, col(Product.id) == RecurringItem.product_id)
        .order_by(col(Product.name))
    ).all()
    return [_recurring_out(r, p) for r, p in rows]


@router.post("/recurring", status_code=status.HTTP_201_CREATED)
def create_recurring(body: RecurringIn, session: DbSession, _user: CurrentUser) -> RecurringOut:
    product = catalog.get_or_create_product(session, body.name, body.aisle)
    if session.exec(select(RecurringItem).where(RecurringItem.product_id == product.id)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "already recurring")
    qty, unit = to_base(body.qty, body.unit)
    rec = RecurringItem(product_id=product.id, qty=qty, unit=unit, mode=body.mode)
    session.add(rec)
    session.flush()
    if rec.mode == RecurringMode.auto:
        # Also put it on the list being shopped for now, not only on future weeks.
        week = planning.get_or_create_active_week(session)
        already = session.exec(
            select(ShoppingItem).where(
                ShoppingItem.week_plan_id == week.id, ShoppingItem.product_id == product.id
            )
        ).first()
        if already is None:
            session.add(
                ShoppingItem(
                    week_plan_id=week.id,
                    product_id=product.id,
                    qty=qty,
                    unit=unit,
                    source=ItemSource.recurring,
                )
            )
        publish(session, "week", week_id=week.id)
    session.commit()
    publish(session, "recurring")
    return _recurring_out(rec, product)


@router.patch("/recurring/{recurring_id}")
def update_recurring(
    recurring_id: int, body: RecurringPatch, session: DbSession, _user: CurrentUser
) -> RecurringOut:
    rec = session.get(RecurringItem, recurring_id)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "recurring item not found")
    fields = body.model_fields_set
    if "qty" in fields or "unit" in fields:
        rec.qty, rec.unit = to_base(
            body.qty if "qty" in fields else rec.qty, body.unit if "unit" in fields else rec.unit
        )
    if body.mode is not None:
        rec.mode = body.mode
    session.add(rec)
    session.commit()
    publish(session, "recurring")
    return _recurring_out(rec, session.get(Product, rec.product_id))


@router.delete("/recurring/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring(recurring_id: int, session: DbSession, _user: CurrentUser) -> None:
    rec = session.get(RecurringItem, recurring_id)
    if rec:
        session.delete(rec)
        session.commit()
        publish(session, "recurring")

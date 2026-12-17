"""Tinder-style meal matching for the active week plan."""

from datetime import date

from sqlmodel import Session, col, select

from ..models import (
    DinderSession,
    DinderVote,
    MealSlot,
    Product,
    Recipe,
    RecipeIngredient,
    RecipeKind,
    User,
    WeekPlan,
    WeekPlanRecipe,
    utcnow,
)
from ..tenancy import current_household
from ..units import format_qty
from . import catalog, planning


class DinderConflictError(ValueError):
    """Raised when an operation violates Dinder slot state rules."""


def _week_human_entries(
    session: Session, week_id: int
) -> list[tuple[WeekPlanRecipe, Recipe, date | None]]:
    sub = catalog.last_planned_subquery()
    rows = session.exec(
        select(WeekPlanRecipe, Recipe, sub.c.last_planned)
        .join(Recipe, col(Recipe.id) == WeekPlanRecipe.recipe_id)
        .outerjoin(sub, sub.c.recipe_id == Recipe.id)
        .where(
            WeekPlanRecipe.week_plan_id == week_id,
            Recipe.kind == RecipeKind.human,
        )
        .order_by(col(WeekPlanRecipe.added_at), col(Recipe.id))
    ).all()
    return list(rows)


def _ingredients_by_recipe(
    session: Session, recipe_ids: list[int]
) -> dict[int, list[tuple[RecipeIngredient, Product]]]:
    if not recipe_ids:
        return {}
    rows = session.exec(
        select(RecipeIngredient, Product)
        .join(Product, col(Product.id) == RecipeIngredient.product_id)
        .where(col(RecipeIngredient.recipe_id).in_(recipe_ids))
        .order_by(col(RecipeIngredient.recipe_id), col(RecipeIngredient.position))
    ).all()
    grouped: dict[int, list[tuple[RecipeIngredient, Product]]] = {rid: [] for rid in recipe_ids}
    for ing, prod in rows:
        grouped[ing.recipe_id].append((ing, prod))
    return grouped


def format_card_ingredients(
    recipe: Recipe,
    planned_servings: int,
    rows: list[tuple[RecipeIngredient, Product]],
) -> list[str]:
    scale = (planned_servings / recipe.servings) if recipe.servings else 1.0
    out: list[str] = []
    for ing, prod in rows:
        qty = ing.qty * scale if ing.qty is not None else None
        qty_str = format_qty(qty, ing.unit)
        line = f"{qty_str} {prod.label}".strip() if qty_str else prod.label
        if ing.note:
            line = f"{line} ({ing.note})"
        out.append(line)
    return out


def _slot_sessions(
    session: Session, week_id: int, day: date, meal_slot: MealSlot
) -> list[DinderSession]:
    return list(
        session.exec(
            select(DinderSession).where(
                DinderSession.week_plan_id == week_id,
                DinderSession.day == day,
                DinderSession.meal_slot == meal_slot,
            )
        ).all()
    )


def _all_users(session: Session) -> list[User]:
    """Household members who can vote: matches must not wait for invited or disabled accounts."""
    return list(
        session.exec(
            select(User)
            .where(
                User.household_id == current_household(session).id,
                col(User.disabled_at).is_(None),
                User.password_hash != "",
            )
            .order_by(col(User.id))
        ).all()
    )


def _is_results_ready(all_users: list[User], sessions: list[DinderSession]) -> bool:
    if len(all_users) < 2:
        return False
    completed = {s.user_id for s in sessions if s.completed_at is not None}
    return all(u.id in completed for u in all_users)


def cast_vote(
    session: Session,
    week: WeekPlan,
    day: date,
    meal_slot: MealSlot,
    user: User,
    recipe_id: int,
    liked: bool,
) -> None:
    entries = _week_human_entries(session, week.id)
    uncooked_ids = {recipe.id for entry, recipe, _last in entries if not entry.cooked}
    if recipe_id not in uncooked_ids:
        raise DinderConflictError("recipe is not available for swiping in the active week")

    all_users = _all_users(session)
    sessions = _slot_sessions(session, week.id, day, meal_slot)
    if _is_results_ready(all_users, sessions):
        raise DinderConflictError("slot already completed; reset to vote again")

    now = utcnow()
    my_session = next((s for s in sessions if s.user_id == user.id), None)
    if my_session is None:
        my_session = DinderSession(
            week_plan_id=week.id,
            day=day,
            meal_slot=meal_slot,
            user_id=user.id,
            created_at=now,
            updated_at=now,
        )
        session.add(my_session)
        session.flush()

    vote = session.exec(
        select(DinderVote).where(
            DinderVote.session_id == my_session.id,
            DinderVote.recipe_id == recipe_id,
        )
    ).first()
    if vote is None:
        vote = DinderVote(session_id=my_session.id, recipe_id=recipe_id, liked=liked, voted_at=now)
    else:
        vote.liked = liked
        vote.voted_at = now
    session.add(vote)
    session.flush()

    voted_ids = set(
        session.exec(select(DinderVote.recipe_id).where(DinderVote.session_id == my_session.id)).all()
    )
    my_session.updated_at = now
    if uncooked_ids and uncooked_ids <= voted_ids:
        my_session.completed_at = now
    else:
        my_session.completed_at = None
    session.add(my_session)
    session.flush()


def undo_last_vote(
    session: Session,
    week: WeekPlan,
    day: date,
    meal_slot: MealSlot,
    user: User,
) -> bool:
    all_users = _all_users(session)
    sessions = _slot_sessions(session, week.id, day, meal_slot)
    if _is_results_ready(all_users, sessions):
        raise DinderConflictError("results already revealed; reset to vote again")

    my_session = next((s for s in sessions if s.user_id == user.id), None)
    if my_session is None:
        return False

    last_vote = session.exec(
        select(DinderVote)
        .where(DinderVote.session_id == my_session.id)
        .order_by(col(DinderVote.voted_at).desc(), col(DinderVote.id).desc())
    ).first()
    if last_vote is None:
        return False

    session.delete(last_vote)
    my_session.completed_at = None
    my_session.updated_at = utcnow()
    session.add(my_session)
    session.flush()
    return True


def reset_slot(
    session: Session,
    week: WeekPlan,
    day: date,
    meal_slot: MealSlot,
    user: User,
    scope: str,
) -> None:
    all_users = _all_users(session)
    sessions = _slot_sessions(session, week.id, day, meal_slot)
    if scope == "me" and _is_results_ready(all_users, sessions):
        raise DinderConflictError("results already revealed; reset the whole slot instead")

    targets = [s for s in sessions if scope == "all" or s.user_id == user.id]
    if not targets:
        return
    target_ids = [s.id for s in targets]
    for vote in session.exec(select(DinderVote).where(col(DinderVote.session_id).in_(target_ids))).all():
        session.delete(vote)
    session.flush()
    for target in targets:
        session.delete(target)
    session.flush()


def get_today_state(session: Session, user: User, day: date | None = None) -> dict:
    """Gather all data needed to serialize today's lunch and dinner Dinder slots."""
    today = day or date.today()
    week = planning.get_or_create_active_week(session)
    all_users = _all_users(session)
    entries = _week_human_entries(session, week.id)
    ing_map = _ingredients_by_recipe(session, [recipe.id for _e, recipe, _l in entries])
    return {
        "week": week,
        "day": today,
        "all_users": all_users,
        "entries": entries,
        "ingredients": ing_map,
        "user": user,
    }

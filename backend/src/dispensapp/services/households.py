"""Household settings that change what the active week contains."""

from sqlmodel import Session, col, select

from ..models import Household, Module, Recipe, RecipeKind, WeekPlan, WeekPlanRecipe
from . import planning


def _active_week(session: Session) -> WeekPlan | None:
    return session.exec(select(WeekPlan).where(col(WeekPlan.closed_at).is_(None))).first()


def set_modules(session: Session, household: Household, modules: set[Module]) -> None:
    """Switch modules on or off. Nothing is deleted: pet recipes only leave the open list."""
    pets_changed = (Module.pets in modules) != (Module.pets in household.modules)
    household.modules = [m.value for m in Module if m in modules]
    session.add(household)
    session.flush()
    if pets_changed and (week := _active_week(session)):
        planning.sync_recipe_items(session, week.id)


def set_servings(session: Session, household: Household, servings: int) -> None:
    """Change the servings of a meal, keeping the number of meals planned in the open week."""
    previous, household.servings = household.servings, servings
    session.add(household)
    session.flush()
    week = _active_week(session)
    if week is None or previous == servings:
        return
    rows = session.exec(
        select(WeekPlanRecipe, Recipe)
        .join(Recipe, col(Recipe.id) == WeekPlanRecipe.recipe_id)
        .where(WeekPlanRecipe.week_plan_id == week.id, Recipe.kind == RecipeKind.human)
    ).all()
    for entry, recipe in rows:
        entry.servings = planning.plan_units(entry, recipe, previous) * servings
        session.add(entry)
    session.flush()
    planning.sync_recipe_items(session, week.id)

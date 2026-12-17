"""Household isolation, enforced on every ORM session.

A request is bound to one household (see api/deps.py). From then on each SELECT on household
data is filtered here, subqueries and `session.get` included, so an endpoint cannot leak or
touch another household's rows by forgetting a condition. Without a household the query fails.

Core statements (`Model.__table__`) are not covered: use them only for cross-household work.
"""

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, with_loader_criteria
from sqlmodel import Session, select

from .models import (
    DinderSession,
    DinderVote,
    Household,
    ImportJob,
    Module,
    Product,
    Recipe,
    RecipeIngredient,
    RecurringItem,
    ShoppingItem,
    WeekPlan,
    WeekPlanRecipe,
)

# Tables with their own household_id; the others belong to a household through their parent.
OWNED = (Product, Recipe, WeekPlan, ImportJob)
CHILDREN = {
    RecipeIngredient: ("recipe_id", Recipe),
    RecurringItem: ("product_id", Product),
    WeekPlanRecipe: ("week_plan_id", WeekPlan),
    ShoppingItem: ("week_plan_id", WeekPlan),
    DinderSession: ("week_plan_id", WeekPlan),
}
HOUSEHOLD_TABLES = (*OWNED, *CHILDREN, DinderVote)

_SCOPE = "household"
_ALL = "all"


class MissingHouseholdError(RuntimeError):
    """Household data was accessed before choosing a household."""


def enter_household(session: Session, household: Household) -> None:
    """Bind the session to one household, replacing any previous one."""
    session.info[_SCOPE] = (household.id, household)


def enter_all_households(session: Session) -> None:
    """Lift the isolation, for work that really spans households (the import queue)."""
    session.info[_SCOPE] = (_ALL, None)


def current_household(session: Session) -> Household:
    _, household = session.info.get(_SCOPE, (None, None))
    if household is None:
        raise MissingHouseholdError("no household selected for this session")
    return household


def module_on(session: Session, module: Module) -> bool:
    return module in current_household(session).modules


def owned_ids(model: type, household_id: int):
    """Core subquery with the ids of a household's rows in one of the OWNED tables."""
    table = model.__table__
    return select(table.c.id).where(table.c.household_id == household_id)


def _criteria(household_id: int):
    for model in OWNED:
        yield model, model.household_id == household_id
    for model, (column, parent) in CHILDREN.items():
        yield model, getattr(model, column).in_(owned_ids(parent, household_id))
    sessions = DinderSession.__table__
    yield (
        DinderVote,
        DinderVote.session_id.in_(
            select(sessions.c.id).where(sessions.c.week_plan_id.in_(owned_ids(WeekPlan, household_id)))
        ),
    )


@event.listens_for(Session, "do_orm_execute")
def _filter_by_household(state: ORMExecuteState) -> None:
    # Refreshes of rows that were already loaded through the filter.
    if state.is_column_load or state.is_relationship_load:
        return
    scope, _ = state.session.info.get(_SCOPE, (None, None))
    if scope == _ALL:
        return
    if scope is None:
        if any(mapper.class_ in HOUSEHOLD_TABLES for mapper in state.all_mappers):
            raise MissingHouseholdError(f"query on household data without a household: {state.statement}")
        scope = -1  # matches nothing, should a subquery still reach household data
    state.statement = state.statement.options(
        *(with_loader_criteria(model, rule, include_aliases=True) for model, rule in _criteria(scope))
    )


@event.listens_for(Session, "before_flush")
def _assign_household(session: Session, _context, _instances) -> None:
    scope, _ = session.info.get(_SCOPE, (None, None))
    for row in session.new:
        if not isinstance(row, OWNED):
            continue
        if row.household_id is None and isinstance(scope, int):
            row.household_id = scope
        if row.household_id is None or (scope != _ALL and row.household_id != scope):
            raise MissingHouseholdError(f"{type(row).__name__} created outside the current household")

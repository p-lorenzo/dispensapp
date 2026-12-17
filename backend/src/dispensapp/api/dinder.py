"""Dinder endpoints: Tinder-style meal matching for today's lunch and dinner."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import col, select

from ..events import publish
from ..models import DinderSession, DinderVote, MealSlot, Module, Recipe, User, WeekPlanRecipe
from ..services import dinder as dinder_svc
from ..services import planning
from ..tenancy import current_household
from .deps import CurrentUser, DbSession, require_module
from .recipes import summary
from .schemas import DinderCardOut, DinderResetIn, DinderSlotOut, DinderTodayOut, DinderVoteIn

router = APIRouter(
    prefix="/api/dinder", tags=["dinder"], dependencies=[Depends(require_module(Module.dinder))]
)


def _card(
    entry: WeekPlanRecipe,
    recipe: Recipe,
    last_planned: date | None,
    ing_map: dict,
    household: int,
) -> DinderCardOut:
    return DinderCardOut(
        recipe=summary(recipe, last_planned),
        servings=entry.servings,
        units=planning.plan_units(entry, recipe, household),
        cooked_units=entry.cooked_units,
        cooked=entry.cooked,
        ingredients=dinder_svc.format_card_ingredients(recipe, entry.servings, ing_map.get(recipe.id, [])),
    )


def _slot_out(session: DbSession, state: dict, meal_slot: MealSlot) -> DinderSlotOut:
    week = state["week"]
    day: date = state["day"]
    all_users: list[User] = state["all_users"]
    entries: list[tuple[WeekPlanRecipe, Recipe, date | None]] = state["entries"]
    ing_map: dict = state["ingredients"]
    me: User = state["user"]

    household_ready = len(all_users) >= 2
    sessions = list(
        session.exec(
            select(DinderSession).where(
                DinderSession.week_plan_id == week.id,
                DinderSession.day == day,
                DinderSession.meal_slot == meal_slot,
            )
        ).all()
    )
    session_ids = [s.id for s in sessions]
    votes_by_session: dict[int, list[DinderVote]] = {sid: [] for sid in session_ids}
    if session_ids:
        for vote in session.exec(
            select(DinderVote)
            .where(col(DinderVote.session_id).in_(session_ids))
            .order_by(col(DinderVote.voted_at), col(DinderVote.id))
        ).all():
            votes_by_session[vote.session_id].append(vote)

    my_session = next((s for s in sessions if s.user_id == me.id), None)
    my_votes = votes_by_session.get(my_session.id, []) if my_session else []
    my_voted_ids = {v.recipe_id for v in my_votes}
    my_completed = bool(my_session and my_session.completed_at is not None)

    completed_user_ids = {s.user_id for s in sessions if s.completed_at is not None}
    waiting_for = [u.display_name for u in all_users if u.id not in completed_user_ids]
    results_ready = household_ready and all(u.id in completed_user_ids for u in all_users)

    uncooked_mains = [(e, r, lp) for e, r, lp in entries if not e.cooked and not r.is_side]
    uncooked_sides = [(e, r, lp) for e, r, lp in entries if not e.cooked and r.is_side]

    valid_ids = {r.id for _e, r, _lp in uncooked_mains} | {r.id for _e, r, _lp in uncooked_sides}
    voted_count = len(my_voted_ids & valid_ids)
    total_count = len(valid_ids)

    household = current_household(session).servings
    if my_completed:
        rem_mains: list[DinderCardOut] = []
        rem_sides: list[DinderCardOut] = []
        current_round = None
    else:
        rem_mains = [
            _card(e, r, lp, ing_map, household) for e, r, lp in uncooked_mains if r.id not in my_voted_ids
        ]
        rem_sides = [
            _card(e, r, lp, ing_map, household) for e, r, lp in uncooked_sides if r.id not in my_voted_ids
        ]
        if rem_mains:
            current_round = "mains"
        elif rem_sides:
            current_round = "sides"
        else:
            current_round = None

    matched_mains: list[DinderCardOut] | None = None
    matched_sides: list[DinderCardOut] | None = None
    if results_ready:
        sessions_by_user = {s.user_id: s for s in sessions}
        liked_sets = [
            {v.recipe_id for v in votes_by_session.get(sessions_by_user[u.id].id, []) if v.liked}
            for u in all_users
        ]
        mutual_ids = set.intersection(*liked_sets) if liked_sets else set()
        # Keep matched recipes visible even after someone taps "Cuciniamo questa" (cooked=True).
        matched_mains = [
            _card(e, r, lp, ing_map, household)
            for e, r, lp in entries
            if not r.is_side and r.id in mutual_ids
        ]
        matched_sides = [
            _card(e, r, lp, ing_map, household)
            for e, r, lp in entries
            if r.is_side and r.id in mutual_ids
        ]

    return DinderSlotOut(
        meal_slot=meal_slot,
        total_mains=len(uncooked_mains),
        total_sides=len(uncooked_sides),
        voted_count=voted_count,
        total_count=total_count,
        can_undo=bool(my_votes) and not results_ready,
        my_completed=my_completed,
        results_ready=results_ready,
        household_ready=household_ready,
        waiting_for=waiting_for,
        current_round=current_round,
        remaining_mains=rem_mains,
        remaining_sides=rem_sides,
        matched_mains=matched_mains,
        matched_sides=matched_sides,
    )


def _today_out(session: DbSession, user: User) -> DinderTodayOut:
    state = dinder_svc.get_today_state(session, user)
    all_users: list[User] = state["all_users"]
    return DinderTodayOut(
        week_id=state["week"].id,
        day=state["day"],
        household_ready=len(all_users) >= 2,
        members=[u.display_name for u in all_users],
        lunch=_slot_out(session, state, MealSlot.lunch),
        dinner=_slot_out(session, state, MealSlot.dinner),
    )


@router.get("/today")
def get_today(session: DbSession, user: CurrentUser) -> DinderTodayOut:
    return _today_out(session, user)


@router.post("/today/{meal_slot}/votes")
def vote(meal_slot: MealSlot, body: DinderVoteIn, session: DbSession, user: CurrentUser) -> DinderTodayOut:
    week = planning.get_or_create_active_week(session)
    try:
        dinder_svc.cast_vote(session, week, date.today(), meal_slot, user, body.recipe_id, body.liked)
    except dinder_svc.DinderConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.commit()
    publish(session, "dinder", meal_slot=meal_slot.value)
    return _today_out(session, user)


@router.delete("/today/{meal_slot}/votes/last")
def undo_vote(meal_slot: MealSlot, session: DbSession, user: CurrentUser) -> DinderTodayOut:
    week = planning.get_or_create_active_week(session)
    try:
        dinder_svc.undo_last_vote(session, week, date.today(), meal_slot, user)
    except dinder_svc.DinderConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.commit()
    publish(session, "dinder", meal_slot=meal_slot.value)
    return _today_out(session, user)


@router.post("/today/{meal_slot}/reset")
def reset(meal_slot: MealSlot, body: DinderResetIn, session: DbSession, user: CurrentUser) -> DinderTodayOut:
    week = planning.get_or_create_active_week(session)
    try:
        dinder_svc.reset_slot(session, week, date.today(), meal_slot, user, body.scope)
    except dinder_svc.DinderConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.commit()
    publish(session, "dinder", meal_slot=meal_slot.value)
    return _today_out(session, user)

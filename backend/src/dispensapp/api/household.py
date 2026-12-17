"""What members can change about their own household. The rest is up to the admin."""

from fastapi import APIRouter

from ..events import publish
from ..services import households
from ..tenancy import current_household
from .deps import CurrentUser, DbSession
from .schemas import HouseholdOut, HouseholdPatch

router = APIRouter(prefix="/api/household", tags=["household"])


@router.patch("")
def update_household(body: HouseholdPatch, session: DbSession, _user: CurrentUser) -> HouseholdOut:
    household = current_household(session)
    households.set_servings(session, household, body.servings)
    session.commit()
    publish(session, "household")
    publish(session, "week")
    return HouseholdOut.model_validate(household, from_attributes=True)

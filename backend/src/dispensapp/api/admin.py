"""Admin dashboard: households, their modules and their accounts.

Shows counts, not content. Recipes of a household are listed only to copy them to another one.
"""

import os
import re
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlmodel import col, func, select
from starlette.background import BackgroundTask

from ..events import broker
from ..models import AccessLink, Household, Product, Recipe, User, WeekPlan, utcnow
from ..services import accounts, admin, catalog, households
from ..tenancy import enter_household
from .deps import CurrentUser, DbSession
from .schemas import (
    AccountIn,
    AccountOut,
    AccountPatch,
    AdminHouseholdIn,
    AdminHouseholdOut,
    AdminHouseholdPatch,
    CopyRecipesIn,
    CopyRecipesOut,
    LinkOut,
    NewAccountOut,
    RecipeRef,
)


def require_admin(request: Request, user: CurrentUser) -> None:
    # Personal tokens end up in shortcuts and agents: they must not manage households.
    if not user.is_admin or "authorization" in request.headers:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")


router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _household(session: DbSession, household_id: int) -> Household:
    household = session.get(Household, household_id)
    if household is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "household not found")
    return household


def _user(session: DbSession, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    return user


def _check_name(session: DbSession, name: str, household_id: int | None = None) -> None:
    same = session.exec(select(Household.id).where(func.lower(Household.name) == name.lower())).first()
    if same is not None and same != household_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "a household with this name exists")


def _members(session: DbSession, household: Household) -> list[User]:
    stmt = select(User).where(User.household_id == household.id).order_by(col(User.id))
    return list(session.exec(stmt).all())


def _account_out(user: User, link: AccessLink | None) -> AccountOut:
    return AccountOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        is_admin=user.is_admin,
        pending=accounts.is_pending(user),
        disabled=user.disabled_at is not None,
        link_expires_at=link.expires_at if link and link.expires_at > utcnow() else None,
    )


def _households_out(session: DbSession, only: int | None = None) -> list[AdminHouseholdOut]:
    links = {link.user_id: link for link in session.exec(select(AccessLink))}
    recipes, products, weeks = (admin.counts(session, m) for m in (Recipe, Product, WeekPlan))
    stmt = select(Household).order_by(col(Household.id))
    if only is not None:
        stmt = stmt.where(Household.id == only)
    return [
        AdminHouseholdOut(
            id=h.id,
            name=h.name,
            servings=h.servings,
            modules=h.modules,
            disabled=h.disabled_at is not None,
            created_at=h.created_at,
            recipes=recipes.get(h.id, 0),
            products=products.get(h.id, 0),
            weeks=weeks.get(h.id, 0),
            members=[_account_out(u, links.get(u.id)) for u in _members(session, h)],
        )
        for h in session.exec(stmt).all()
    ]


# --- households -------------------------------------------------------------------


@router.get("/households")
def list_households(session: DbSession) -> list[AdminHouseholdOut]:
    return _households_out(session)


@router.post("/households", status_code=status.HTTP_201_CREATED)
def create_household(body: AdminHouseholdIn, session: DbSession) -> AdminHouseholdOut:
    _check_name(session, body.name)
    household = Household(name=body.name, servings=body.servings)
    session.add(household)
    session.commit()
    return _households_out(session, household.id)[0]


@router.patch("/households/{household_id}")
def update_household(household_id: int, body: AdminHouseholdPatch, session: DbSession) -> AdminHouseholdOut:
    household = _household(session, household_id)
    members = _members(session, household)
    if body.disabled and any(u.is_admin for u in members):
        raise HTTPException(status.HTTP_409_CONFLICT, "the household of an admin cannot be disabled")
    if body.name is not None:
        _check_name(session, body.name, household_id)
        household.name = body.name
    if body.disabled is not None and body.disabled != (household.disabled_at is not None):
        household.disabled_at = utcnow() if body.disabled else None
    session.add(household)
    if body.modules is not None:
        enter_household(session, household)
        households.set_modules(session, household, set(body.modules))
    session.commit()
    if body.disabled:
        broker.disconnect({u.id for u in members})
    broker.publish(household_id, "household")
    broker.publish(household_id, "week")
    return _households_out(session, household_id)[0]


@router.delete("/households/{household_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_household(household_id: int, confirm: str, session: DbSession) -> None:
    """Irreversible: only for a disabled household, repeating its name in `confirm`."""
    household = _household(session, household_id)
    members = _members(session, household)
    if household.disabled_at is None or any(u.is_admin for u in members):
        raise HTTPException(status.HTTP_409_CONFLICT, "disable the household first")
    if confirm.strip() != household.name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "the name does not match")
    images = admin.delete_household(session, household_id)
    session.commit()
    for image in images:
        catalog.delete_image(image)


@router.get("/households/{household_id}/export")
def export_household(household_id: int, session: DbSession) -> FileResponse:
    household = _household(session, household_id)
    ascii_name = unicodedata.normalize("NFKD", household.name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or str(household_id)
    handle, name = tempfile.mkstemp(suffix=".zip")
    os.close(handle)
    path = Path(name)
    try:
        admin.export_household(session, household, path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"dispensapp-{slug}-{date.today()}.zip",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.get("/households/{household_id}/recipes")
def list_copyable_recipes(household_id: int, session: DbSession) -> list[RecipeRef]:
    household = _household(session, household_id)
    return [RecipeRef(id=r.id, title=r.title) for r in admin.copyable_recipes(session, household)]


@router.post("/households/{household_id}/copy-recipes")
def copy_recipes(household_id: int, body: CopyRecipesIn, session: DbSession) -> CopyRecipesOut:
    target, source = _household(session, household_id), _household(session, body.source_id)
    if target.id == source.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "choose two different households")
    chosen = set(body.recipe_ids) if body.recipe_ids is not None else None
    copied, skipped = admin.copy_recipes(session, source, target, chosen)
    session.commit()
    broker.publish(household_id, "recipes")
    broker.publish(household_id, "products")
    return CopyRecipesOut(copied=copied, skipped=skipped)


# --- accounts ---------------------------------------------------------------------


@router.post("/households/{household_id}/accounts", status_code=status.HTTP_201_CREATED)
def create_account(household_id: int, body: AccountIn, session: DbSession) -> NewAccountOut:
    """Invite someone: the account works once they open the link and choose a password."""
    household = _household(session, household_id)
    if session.exec(select(User.id).where(User.username == body.username)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "username taken")
    user = User(household_id=household.id, username=body.username, display_name=body.display_name)
    session.add(user)
    session.flush()
    token, expires_at = accounts.create_link(session, user)
    session.commit()
    link = session.exec(select(AccessLink).where(AccessLink.user_id == user.id)).one()
    return NewAccountOut(account=_account_out(user, link), link=LinkOut(token=token, expires_at=expires_at))


@router.patch("/accounts/{user_id}")
def update_account(
    user_id: int, body: AccountPatch, admin_user: CurrentUser, session: DbSession
) -> AccountOut:
    user = _user(session, user_id)
    previous = user.household_id
    if body.disabled and user.id == admin_user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "you cannot disable your own account")
    if body.household_id is not None and body.household_id != previous:
        target = _household(session, body.household_id)
        if user.is_admin and target.disabled_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "an admin cannot move to a disabled household")
        user.household_id = target.id
    if body.disabled:
        accounts.disable(session, user)
    elif body.disabled is False:
        user.disabled_at = None
    session.add(user)
    session.commit()
    if body.disabled or user.household_id != previous:
        broker.disconnect({user.id})
    for household_id in {previous, user.household_id}:
        broker.publish(household_id, "dinder")
    link = session.exec(select(AccessLink).where(AccessLink.user_id == user.id)).first()
    return _account_out(user, link)


@router.delete("/accounts/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invited_account(user_id: int, session: DbSession) -> None:
    """Withdraw an invitation. Accounts that were used are disabled instead, to keep the history."""
    user = _user(session, user_id)
    if not accounts.is_pending(user):
        raise HTTPException(status.HTTP_409_CONFLICT, "disable the account instead")
    accounts.revoke_link(session, user)
    session.delete(user)
    session.commit()


@router.post("/accounts/{user_id}/link")
def create_account_link(user_id: int, session: DbSession) -> LinkOut:
    """Invitation or password reset link. It replaces the previous one and is shown only now."""
    user = _user(session, user_id)
    if user.disabled_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "the account is disabled")
    token, expires_at = accounts.create_link(session, user)
    session.commit()
    return LinkOut(token=token, expires_at=expires_at)


@router.delete("/accounts/{user_id}/link", status_code=status.HTTP_204_NO_CONTENT)
def revoke_account_link(user_id: int, session: DbSession) -> None:
    accounts.revoke_link(session, _user(session, user_id))
    session.commit()

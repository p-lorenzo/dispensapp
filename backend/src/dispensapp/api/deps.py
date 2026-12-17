"""Authentication dependencies.

Two ways in: the session cookie (PWA) or a personal bearer token (iOS Shortcut,
import agents). Both resolve to the same User, and bind the database session to its household.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlmodel import Session, select

from ..db import get_session
from ..models import AuthSession, Household, Module, User, utcnow
from ..security import hash_token
from ..tenancy import enter_household, module_on

SESSION_COOKIE = "dispensapp_session"

DbSession = Annotated[Session, Depends(get_session)]


def has_access(user: User, household: Household) -> bool:
    return user.disabled_at is None and household.disabled_at is None


def current_user(request: Request, session: DbSession) -> User:
    user = _authenticate(request, session)
    household = session.get(Household, user.household_id)
    if not has_access(user, household):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "access disabled")
    enter_household(session, household)
    return user


def _authenticate(request: Request, session: Session) -> User:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token_hash = hash_token(auth[7:].strip())
        user = session.exec(select(User).where(User.api_token_hash == token_hash)).first()
        if user:
            return user
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")

    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        auth_session = session.get(AuthSession, hash_token(raw))
        if auth_session and auth_session.expires_at > utcnow():
            user = session.get(User, auth_session.user_id)
            if user:
                return user
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")


CurrentUser = Annotated[User, Depends(current_user)]


def check_module(session: Session, module: Module) -> None:
    if not module_on(session, module):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"module {module} is off")


def require_module(module: Module) -> Callable[..., None]:
    """Dependency for endpoints that belong entirely to a module."""

    def check(session: DbSession, _user: CurrentUser) -> None:
        check_module(session, module)

    return check

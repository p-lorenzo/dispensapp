from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlmodel import select

from ..config import get_settings
from ..events import publish
from ..models import AuthSession, Household, User, utcnow
from ..security import UNKNOWN_USER_HASH, hash_password, hash_token, new_token, verify_password
from ..services import accounts
from ..throttle import client_key
from .deps import SESSION_COOKIE, CurrentUser, DbSession, has_access
from .schemas import (
    HouseholdOut,
    LinkAcceptIn,
    LinkIn,
    LinkPreviewOut,
    LoginIn,
    PasswordChangeIn,
    ProfilePatch,
    TokenOut,
    UserOut,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(session: DbSession, user: User) -> UserOut:
    household = session.get(Household, user.household_id)
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        has_api_token=user.api_token_hash is not None,
        is_admin=user.is_admin,
        household=HouseholdOut.model_validate(household, from_attributes=True),
    )


def start_session(session: DbSession, response: Response, user: User) -> None:
    """Sign a user in on this device; the caller commits."""
    settings = get_settings()
    token = new_token()
    session.add(
        AuthSession(
            id=hash_token(token),
            user_id=user.id,
            expires_at=utcnow() + timedelta(days=settings.session_days),
        )
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _client_address(request: Request) -> str:
    header = get_settings().client_ip_header
    direct = request.client.host if request.client else ""
    return (request.headers.get(header) if header else None) or direct


@router.post("/login", responses={429: {}})
def login(body: LoginIn, request: Request, response: Response, session: DbSession) -> UserOut:
    username = body.username.strip().lower()
    throttle, client = request.app.state.login_throttle, client_key(_client_address(request))
    if wait := throttle.acquire(client, username):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "too many login attempts", headers={"Retry-After": str(wait)}
        )
    user = session.exec(select(User).where(User.username == username)).first()
    valid = verify_password(body.password, (user and user.password_hash) or UNKNOWN_USER_HASH)
    if user is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    throttle.release(client, username)
    if not has_access(user, session.get(Household, user.household_id)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "access disabled")
    start_session(session, response, user)
    session.commit()
    return user_out(session, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, session: DbSession) -> None:
    raw = request.cookies.get(SESSION_COOKIE)
    if raw and (auth_session := session.get(AuthSession, hash_token(raw))):
        session.delete(auth_session)
        session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


def _link_user(session: DbSession, token: str) -> tuple[User, Household]:
    user = accounts.user_by_link(session, token)
    household = session.get(Household, user.household_id) if user else None
    if user is None or not has_access(user, household):
        raise HTTPException(status.HTTP_410_GONE, "link expired or already used")
    return user, household


# The token travels in the body, and in the URL fragment of the page, so it never reaches access logs.
@router.post("/link", responses={410: {}})
def preview_link(body: LinkIn, session: DbSession) -> LinkPreviewOut:
    user, household = _link_user(session, body.token)
    return LinkPreviewOut(
        username=user.username,
        display_name=user.display_name,
        household=household.name,
        is_invite=accounts.is_pending(user),
    )


@router.post("/link/accept", responses={410: {}})
def accept_link(body: LinkAcceptIn, response: Response, session: DbSession) -> UserOut:
    """Choose the password and sign in on this device."""
    user, _household = _link_user(session, body.token)
    accounts.use_link(session, user, body.password)
    start_session(session, response, user)
    session.commit()
    return user_out(session, user)


@router.get("/me")
def me(user: CurrentUser, session: DbSession) -> UserOut:
    return user_out(session, user)


@router.patch("/me")
def update_profile(body: ProfilePatch, user: CurrentUser, session: DbSession) -> UserOut:
    user.display_name = body.display_name
    session.add(user)
    session.commit()
    publish(session, "household")
    return user_out(session, user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordChangeIn, request: Request, user: CurrentUser, session: DbSession) -> None:
    """Signs out every other device."""
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "wrong password")
    user.password_hash = hash_password(body.new)
    session.add(user)
    accounts.end_sessions(session, user, keep=request.cookies.get(SESSION_COOKIE))
    session.commit()


@router.post("/token")
def rotate_token(user: CurrentUser, session: DbSession) -> TokenOut:
    """Create (or replace) the personal API token. It is shown only once."""
    token = new_token()
    user.api_token_hash = hash_token(token)
    session.add(user)
    session.commit()
    return TokenOut(token=token)


@router.delete("/token", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(user: CurrentUser, session: DbSession) -> None:
    user.api_token_hash = None
    session.add(user)
    session.commit()

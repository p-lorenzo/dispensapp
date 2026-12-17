from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlmodel import select

from ..config import get_settings
from ..models import AuthSession, Household, User, utcnow
from ..security import UNKNOWN_USER_HASH, hash_token, new_token, verify_password
from ..throttle import client_key
from .deps import SESSION_COOKIE, CurrentUser, DbSession, has_access
from .schemas import LoginIn, TokenOut, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        has_api_token=user.api_token_hash is not None,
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
    settings = get_settings()
    token = new_token()
    session.add(
        AuthSession(
            id=hash_token(token),
            user_id=user.id,
            expires_at=utcnow() + timedelta(days=settings.session_days),
        )
    )
    session.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return user_out(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, session: DbSession) -> None:
    raw = request.cookies.get(SESSION_COOKIE)
    if raw and (auth_session := session.get(AuthSession, hash_token(raw))):
        session.delete(auth_session)
        session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return user_out(user)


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

"""Accounts: sessions and the single-use links used to choose a password."""

from datetime import datetime, timedelta

from sqlmodel import Session, select

from ..models import AccessLink, AuthSession, User, utcnow
from ..security import hash_password, hash_token, new_token

INVITE_LIFETIME = timedelta(days=7)
RESET_LIFETIME = timedelta(hours=24)


def is_pending(user: User) -> bool:
    """Invited, but no password chosen yet."""
    return not user.password_hash


def end_sessions(session: Session, user: User, keep: str | None = None) -> None:
    """Sign a user out everywhere, except for the session with the cookie value `keep`."""
    for auth_session in session.exec(select(AuthSession).where(AuthSession.user_id == user.id)):
        if not keep or auth_session.id != hash_token(keep):
            session.delete(auth_session)


def revoke_link(session: Session, user: User) -> None:
    for link in session.exec(select(AccessLink).where(AccessLink.user_id == user.id)):
        session.delete(link)
    session.flush()


def create_link(session: Session, user: User) -> tuple[str, datetime]:
    """New invite or password reset link, replacing the previous one. The token is never stored."""
    revoke_link(session, user)
    token = new_token()
    expires_at = utcnow() + (INVITE_LIFETIME if is_pending(user) else RESET_LIFETIME)
    session.add(AccessLink(id=hash_token(token), user_id=user.id, expires_at=expires_at))
    return token, expires_at


def user_by_link(session: Session, token: str) -> User | None:
    link = session.get(AccessLink, hash_token(token))
    if link is None or link.expires_at <= utcnow():
        return None
    return session.get(User, link.user_id)


def use_link(session: Session, user: User, password: str) -> None:
    """Set the password and burn the link. Whoever knew the old password is signed out."""
    user.password_hash = hash_password(password)
    session.add(user)
    revoke_link(session, user)
    end_sessions(session, user)


def disable(session: Session, user: User) -> None:
    """Revoke every way in. What the person did stays in the household history."""
    user.disabled_at = utcnow()
    user.api_token_hash = None
    session.add(user)
    revoke_link(session, user)
    end_sessions(session, user)

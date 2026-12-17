"""Server-side commands: first account, emergency password reset, migrations.

Everyday household and account management happens in the app, under /admin.
"""

import argparse
import getpass
import sys

from sqlmodel import Session, col, select

from .db import get_engine, migrate
from .models import Household, Module, User
from .security import hash_password


def _ask_password() -> str:
    if not sys.stdin.isatty():
        # Scripted use: `echo "$PASSWORD" | dispensapp create-user giada`.
        first = sys.stdin.readline().rstrip("\n")
        if len(first) < 8:
            sys.exit("password must be at least 8 characters")
        return first
    first = getpass.getpass("Password: ")
    if len(first) < 8:
        sys.exit("password must be at least 8 characters")
    if getpass.getpass("Repeat: ") != first:
        sys.exit("passwords do not match")
    return first


def _household(session: Session, name: str | None) -> Household:
    stmt = select(Household).order_by(col(Household.id))
    household = session.exec(stmt.where(Household.name == name) if name else stmt).first()
    if household is None:
        first = session.exec(select(Household)).first() is None
        # Whoever installs the app gets everything; later households start with the defaults.
        household = Household(name=name or "Casa")
        if first:
            household.modules = [m.value for m in Module]
        session.add(household)
        session.flush()
    return household


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="dispensapp")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create-user")
    create.add_argument("username")
    create.add_argument("--display-name")
    create.add_argument("--household", help="name; created if missing (default: the first household)")
    create.add_argument("--admin", action="store_true", help="can manage households and accounts")
    reset = sub.add_parser("set-password")
    reset.add_argument("username")
    sub.add_parser("migrate")
    args = parser.parse_args(argv)

    migrate()
    if args.cmd == "migrate":
        return

    username = args.username.strip().lower()
    with Session(get_engine()) as session:
        user = session.exec(select(User).where(User.username == username)).first()
        if args.cmd == "create-user":
            if user:
                sys.exit(f"user {username} already exists")
            password_hash = hash_password(_ask_password())
            session.add(
                User(
                    username=username,
                    display_name=args.display_name or args.username,
                    password_hash=password_hash,
                    household_id=_household(session, args.household).id,
                    is_admin=args.admin,
                )
            )
        else:
            if not user:
                sys.exit(f"user {username} not found")
            user.password_hash = hash_password(_ask_password())
            session.add(user)
        session.commit()
    print("ok")


if __name__ == "__main__":
    main()

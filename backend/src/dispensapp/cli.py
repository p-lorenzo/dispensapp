"""Admin commands: `dispensapp create-user`, `dispensapp set-password`, `dispensapp migrate`."""

import argparse
import getpass
import sys

from sqlmodel import Session, select

from .db import get_engine, migrate
from .models import User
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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="dispensapp")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create-user")
    create.add_argument("username")
    create.add_argument("--display-name")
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
            session.add(
                User(
                    username=username,
                    display_name=args.display_name or args.username,
                    password_hash=hash_password(_ask_password()),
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

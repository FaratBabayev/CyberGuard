"""Create and manage CyberGuard users (D-16). Run from the project root:

    python scripts\\manage_users.py create --username alice --role analyst
    python scripts\\manage_users.py list
    python scripts\\manage_users.py set-role --username alice --role viewer
    python scripts\\manage_users.py reset-password --username alice
    python scripts\\manage_users.py disable --username alice     (also signs the user out)
    python scripts\\manage_users.py enable --username alice

Passwords are typed in twice (hidden). They are never accepted as command-line arguments or
environment variables, because those end up in shell history and process lists. The database
stores only a scrypt hash. Uses DATABASE_URL from .env.
"""
import argparse
import getpass
import re
import sys
from pathlib import Path
from typing import Callable, List, Optional, TextIO

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg  # noqa: E402

from backend.app.auth.passwords import hash_password, password_problem  # noqa: E402
from backend.app.config import ConfigError, load_settings  # noqa: E402
from backend.app.db import connect  # noqa: E402
from backend.app.repositories import users_repo  # noqa: E402

ROLES = ("analyst", "viewer")
USERNAME_PATTERN = re.compile(r"^[a-z0-9_.-]{3,32}$")


class CommandError(Exception):
    """A problem the user can fix; the message is printed as is."""


def _username(value: str) -> str:
    value = value.strip().lower()
    if not USERNAME_PATTERN.match(value):
        raise argparse.ArgumentTypeError(
            "use 3-32 characters: lowercase letters, digits, dot, dash or underscore")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage CyberGuard users.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a user (asks for the password)")
    create.add_argument("--username", required=True, type=_username)
    create.add_argument("--role", required=True, choices=ROLES)
    commands.add_parser("list", help="list users (never shows passwords)")
    role = commands.add_parser("set-role", help="change a user's role")
    role.add_argument("--username", required=True, type=_username)
    role.add_argument("--role", required=True, choices=ROLES)
    for name, text in (("disable", "block sign-in and end the user's sessions"),
                       ("enable", "allow sign-in again"),
                       ("reset-password", "set a new password and end the user's sessions")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--username", required=True, type=_username)
    return parser


def ask_new_password(username: str, ask: Callable[[str], str]) -> str:
    password = ask("New password: ")
    problem = password_problem(password, username)
    if problem:
        raise CommandError(problem)
    if ask("Repeat the password: ") != password:
        raise CommandError("The two passwords are not the same. Nothing was changed.")
    return password


def run(argv: List[str], database_url: str, ask: Callable[[str], str] = getpass.getpass,
        out: TextIO = sys.stdout) -> int:
    args = build_parser().parse_args(argv)
    with connect(database_url) as connection:
        if args.command == "create":
            if users_repo.get_by_username(connection, args.username) is not None:
                raise CommandError(f"User '{args.username}' already exists.")
            password = ask_new_password(args.username, ask)
            users_repo.insert_user(connection, args.username, hash_password(password), args.role)
            print(f"User '{args.username}' created with role {args.role}.", file=out)
        elif args.command == "list":
            rows = users_repo.list_users(connection)
            if not rows:
                print("No users yet. Create one with: python scripts\\manage_users.py create "
                      "--username NAME --role analyst", file=out)
            for row in rows:
                state = "active" if row["is_active"] else "disabled"
                print(f"{row['username']:<32} {row['role']:<8} {state}", file=out)
        elif args.command == "set-role":
            if not users_repo.set_role(connection, args.username, args.role):
                raise CommandError(f"User '{args.username}' does not exist.")
            print(f"User '{args.username}' now has role {args.role}.", file=out)
        elif args.command in ("disable", "enable"):
            user_id = users_repo.set_active(connection, args.username, args.command == "enable")
            if user_id is None:
                raise CommandError(f"User '{args.username}' does not exist.")
            if args.command == "disable":
                ended = users_repo.delete_user_sessions(connection, user_id)
                print(f"User '{args.username}' disabled ({ended} session(s) ended).", file=out)
            else:
                print(f"User '{args.username}' enabled.", file=out)
        elif args.command == "reset-password":
            if users_repo.get_by_username(connection, args.username) is None:
                raise CommandError(f"User '{args.username}' does not exist.")
            password = ask_new_password(args.username, ask)
            user_id = users_repo.set_password_hash(connection, args.username, hash_password(password))
            users_repo.delete_user_sessions(connection, user_id)
            print(f"Password for '{args.username}' changed; old sessions ended.", file=out)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    try:
        settings = load_settings()
        return run(sys.argv[1:] if argv is None else argv, settings.database_url)
    except (ConfigError, CommandError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except psycopg.Error as error:
        print(f"Error: database problem ({type(error).__name__}). Check DATABASE_URL and run "
              "python database\\init_db.py first.", file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Nothing was changed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

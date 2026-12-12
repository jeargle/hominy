"""``hominy-admin``: create the admin account, or set a new password for it.

    uv run hominy-admin                    # asks for the password
    echo "$PW" | uv run hominy-admin --password-stdin

Run it once after ``alembic upgrade head`` to be able to log in. Running it
again changes the admin's password and logs the admin out everywhere.
"""

import argparse
import getpass
import sys

from hominy.main import registry  # noqa: F401  (configures every model)
from hominy.main.db import SessionLocal
from hominy.user import api


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hominy-admin",
        description="Create the hominy admin account, or set its password.",
    )
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from the first line of standard input",
    )
    args = parser.parse_args(argv)

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("New admin password: ")
        if getpass.getpass("Again: ") != password:
            print("The passwords don't match.", file=sys.stderr)
            return 1

    with SessionLocal() as session:
        existed = any(u["is_admin"] for u in api.request_users(session))
        try:
            admin = api.set_admin_password(session, password)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
    verb = "Changed the password of" if existed else "Created"
    print(f"{verb} the admin account {admin['username']!r}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

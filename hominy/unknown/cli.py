"""``hominy-unknowns``: give accounts with no owner or no platform an
Unknown placeholder (#88), so they show up as things to look into.

    uv run hominy-unknowns --dry-run       # just count
    uv run hominy-unknowns                 # every project
    uv run hominy-unknowns --project UUID  # one project

Imports already do this for new accounts; this is for accounts made before,
or entered by hand. Running it again only fills gaps that are left.
"""

import argparse
import sys

from hominy.main import registry  # noqa: F401  (configures every model)
from hominy.main.api import NotFoundError
from hominy.main.db import SessionLocal
from hominy.unknown.api import fill_account_gaps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hominy-unknowns",
        description="Give accounts with no owner or no platform an Unknown.",
    )
    parser.add_argument("--project", help="only accounts in this project (UUID)")
    parser.add_argument(
        "--dry-run", action="store_true", help="count the gaps, change nothing"
    )
    args = parser.parse_args(argv)

    with SessionLocal() as session:
        try:
            result = fill_account_gaps(session, args.project, dry_run=args.dry_run)
        except (NotFoundError, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
    verb = "Would add" if args.dry_run else "Added"
    print(
        f"{verb} {result['owners']} unknown owner(s) and {result['platforms']} "
        f"unknown platform(s) for {result['accounts']} account(s)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

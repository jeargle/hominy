"""``hominy-mine``: mine text for what it says about one subject, and print
the findings as JSON. Nothing is written to the database.

    uv run hominy-mine --subject <uuid> article.txt
    uv run hominy-mine --subject <uuid> --kind works_for --kind married_to -
    uv run hominy-mine --name "John Dean" --name "John Wesley Dean III" a.txt

``--subject`` reads the element's names and identifiers from the database;
``--name`` (repeatable, with ``--type``) mines for a subject that isn't in
it. Needs ``uv sync --extra mining``.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from hominy.mining.document import Document
from hominy.mining.nlp import MiningUnavailable


def _datetime(value: str) -> datetime:
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise argparse.ArgumentTypeError("give a timezone, e.g. 2024-05-01T12:00Z")
    return when


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hominy-mine",
        description="Find what a text says about one person, organization, "
        "place or event, and print the findings as JSON.",
    )
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--subject", help="UUID of the element to mine for")
    who.add_argument(
        "--name",
        action="append",
        help="a name of a subject that isn't in the database (repeatable)",
    )
    parser.add_argument(
        "--type",
        default="person",
        help="element type of a --name subject (default: person)",
    )
    parser.add_argument(
        "--identifier",
        action="append",
        default=[],
        metavar="KIND:VALUE",
        help="a known identifier of a --name subject, e.g. email:a@b.org",
    )
    parser.add_argument(
        "--kind",
        action="append",
        help="only look for these relationship kinds (repeatable)",
    )
    parser.add_argument(
        "--rules",
        action="append",
        default=[],
        type=Path,
        help="extra relation rules file, in the form of relations.json",
    )
    parser.add_argument("--url", help="where the text came from")
    parser.add_argument(
        "--retrieved-at",
        type=_datetime,
        help="when it was retrieved (ISO 8601 with a timezone); also the "
        "base for relative dates like 'yesterday'",
    )
    parser.add_argument("--datafile", help="UUID of the data file it is")
    parser.add_argument(
        "--region",
        default="US",
        help="country of phone numbers written without +code (default: US)",
    )
    parser.add_argument("--compact", action="store_true", help="one line of JSON")
    parser.add_argument(
        "file",
        nargs="?",
        default="-",
        help="text file to mine (default: standard input)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.file == "-":
        text = sys.stdin.read()
    else:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    document = Document(
        text,
        url=args.url,
        retrieved_at=args.retrieved_at,
        datafile_uuid=args.datafile,
    )
    try:
        result = _run(args, document)
    except (MiningUnavailable, ValueError, LookupError) as e:
        print(f"hominy-mine: {e}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=None if args.compact else 2, default=str)
    print()
    return 0


def _run(args, document: Document) -> dict:
    from hominy.mining import relations
    from hominy.mining.extract import mine, mine_element
    from hominy.mining.subject import Subject

    rules = relations.load_rules(args.rules)
    if args.name:
        identifiers = []
        for item in args.identifier:
            kind, sep, value = item.partition(":")
            if not sep:
                raise ValueError(f"--identifier {item!r}: use KIND:VALUE")
            identifiers.append((kind, value))
        subject = Subject(args.name, type=args.type, identifiers=identifiers)
        return mine(document, subject, args.kind, region=args.region, rules=rules)

    from sqlalchemy.exc import OperationalError

    from hominy.main import registry  # noqa: F401  (configures every model)
    from hominy.main.db import SessionLocal

    with SessionLocal() as session:
        try:
            return mine_element(
                session,
                args.subject,
                document,
                args.kind,
                region=args.region,
                rules=rules,
            )
        except OperationalError as e:
            raise LookupError(f"can't read the database ({e.orig})") from None


if __name__ == "__main__":
    sys.exit(main())

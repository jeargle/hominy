"""``hominy-mine``: mine a text file, IRC log, web page, PDF or EPUB for what
it says about one subject, and print the findings as JSON. Nothing is written
to the database, unless ``--save`` keeps the file as a DataFile.

    uv run hominy-mine --subject <uuid> article.txt
    uv run hominy-mine --subject <uuid> --kind works_for --kind married_to -
    uv run hominy-mine --name "John Dean" --name "John Wesley Dean III" a.txt
    uv run hominy-mine --subject <uuid> --save '#watergate_20240102.log'
    uv run hominy-mine --subject <uuid> --fetch https://example.org/about

``--subject`` reads the element's names and identifiers from the database;
``--name`` (repeatable, with ``--type``) mines for a subject that isn't in
it. The format is detected unless ``--format`` says. Needs
``uv sync --extra mining``.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from hominy.mining.adapters import FORMATS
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
    parser.add_argument(
        "--format",
        choices=FORMATS,
        help="how to read the file (default: detected from its content and name)",
    )
    parser.add_argument(
        "--fetch",
        metavar="URL",
        help="fetch this web page (or PDF, EPUB...) and mine it instead of a file",
    )
    parser.add_argument(
        "--nick",
        action="append",
        default=[],
        help="an IRC nick that is the subject, besides its usernames "
        "(repeatable); what it says in the first person is about the subject",
    )
    parser.add_argument("--channel", help="IRC channel (default: from the file name)")
    parser.add_argument("--network", help="IRC network")
    parser.add_argument(
        "--date",
        help="day of an IRC log whose lines don't say, YYYY-MM-DD "
        "(default: from the file name)",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="keep the file as a DataFile in the subject's projects (or "
        "--project), linked to the subject; the findings' sources point at it",
    )
    parser.add_argument(
        "--project",
        action="append",
        help="project UUID for --save (repeatable; default: the subject's)",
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
        help="file to mine (default: standard input)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.save and not args.subject:
        parser.error("--save needs --subject")
    if args.save and args.datafile:
        parser.error("--save makes the data file; leave out --datafile")
    try:
        data, document = _read(args)
        result = _run(args, data, document)
    except (MiningUnavailable, ValueError, LookupError, OSError) as e:
        print(f"hominy-mine: {e}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=None if args.compact else 2, default=str)
    print()
    return 0


def _read(args):
    """The raw bytes and the ``Document`` to mine."""
    from hominy.mining.adapters import fetch_document, load_document

    options = {
        "channel": args.channel,
        "network": args.network,
        "date": args.date,
        "datafile_uuid": args.datafile,
    }
    if args.fetch:
        document, fetched = fetch_document(args.fetch, args.format, **options)
        return (fetched.content, fetched.filename), document
    if args.file == "-":
        data, filename = sys.stdin.buffer.read(), None
    else:
        data, filename = Path(args.file).read_bytes(), Path(args.file).name
    document = load_document(
        data,
        args.format,
        filename=filename,
        url=args.url,
        retrieved_at=args.retrieved_at,
        **options,
    )
    return (data, filename), document


def _run(args, data, document) -> dict:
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
        subject = Subject(
            args.name, type=args.type, identifiers=identifiers, nicks=args.nick
        )
        return mine(document, subject, args.kind, region=args.region, rules=rules)

    from sqlalchemy.exc import OperationalError

    from hominy.main import registry  # noqa: F401  (configures every model)
    from hominy.main.db import SessionLocal

    with SessionLocal() as session:
        try:
            if args.save:
                datafile = _save(session, args, data, document)
                document.datafile_uuid = datafile["uuid"]
            return mine_element(
                session,
                args.subject,
                document,
                args.kind,
                nicks=args.nick,
                region=args.region,
                rules=rules,
            )
        except OperationalError as e:
            raise LookupError(f"can't read the database ({e.orig})") from None


def _save(session, args, data, document) -> dict:
    from hominy.main.api import get_element
    from hominy.main.models import Element
    from hominy.mining.store import save_datafile

    content, filename = data
    subject = get_element(session, Element, args.subject)
    projects = args.project or [p.uuid for p in subject.projects]
    return save_datafile(
        session,
        content,
        filename or f"stdin.{document.format}",
        project_uuids=projects,
        element_uuids=[subject.uuid],
        url=document.url,
        description=document.title,
    )


if __name__ == "__main__":
    sys.exit(main())

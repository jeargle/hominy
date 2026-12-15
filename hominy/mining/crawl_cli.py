"""``hominy-crawl``: crawl the web for what it says about people,
organizations, places or events, and store it as a proposal to review.

    uv run hominy-crawl --subject <uuid>
    uv run hominy-crawl --subject <uuid> https://example.org/about
    uv run hominy-crawl --subject <uuid> --sites sites.txt --link-depth 0
    uv run hominy-crawl --subject <uuid> --max-pages 50 --save
    uv run hominy-crawl --dry-run https://example.org/

Seeds are the URLs given, the entries of a ``--sites`` list (``{}`` stands
for each of the subjects' usernames) and, unless ``--no-graph``, the URLs of
the subjects' webpages and accounts. The crawl obeys robots.txt, stays on
the seeds' hosts (or ``--domain``), follows links ``--link-depth`` deep and
waits ``--delay`` seconds between requests to a host. Pages are cached in
``HOMINY_CRAWL_CACHE`` (default ``crawl-cache``) for a week; ``--refresh``
fetches them again. ``--dry-run`` only crawls and lists the pages. Needs
``uv sync --extra mining``.
"""

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from hominy.mining import crawl
from hominy.mining.nlp import MiningUnavailable


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hominy-crawl",
        description="Crawl web pages, mine them for people, organizations, "
        "places or events, and store what they say as a proposal.",
    )
    parser.add_argument("seeds", nargs="*", metavar="URL", help="URLs to start from")
    parser.add_argument(
        "--subject",
        action="append",
        default=[],
        help="UUID of an element to mine for (repeatable); a project stands "
        "for all its members",
    )
    parser.add_argument("--project", help="project UUID (default: the subject's)")
    parser.add_argument(
        "--sites",
        type=Path,
        help="a site list: one URL per line, {} for a username, # comments",
    )
    parser.add_argument(
        "--no-graph",
        action="store_true",
        help="don't start from the subjects' webpages and accounts",
    )
    parser.add_argument(
        "--link-depth",
        type=int,
        default=crawl.MAX_DEPTH,
        help=f"links to follow from a seed (default: {crawl.MAX_DEPTH})",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=crawl.MAX_PAGES,
        help=f"most pages to fetch (default: {crawl.MAX_PAGES})",
    )
    parser.add_argument(
        "--domain",
        action="append",
        help="a host to stay on, with its subdomains (repeatable; default: the seeds')",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=crawl.DELAY,
        help=f"seconds between requests to a host (default: {crawl.DELAY})",
    )
    parser.add_argument(
        "--cache", type=Path, help="cache folder (default: HOMINY_CRAWL_CACHE)"
    )
    parser.add_argument(
        "--refresh", action="store_true", help="fetch pages again even if cached"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="keep each page that says something about a subject as a DataFile",
    )
    parser.add_argument(
        "--mode",
        choices=("build-out", "evidence"),
        default="build-out",
        help="build-out (default): new elements and relationships too; "
        "evidence: only evidence for relationships between the subjects",
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=0,
        help="also mine for the elements this many links from the subjects",
    )
    parser.add_argument(
        "--kind",
        action="append",
        help="only look for these relationship kinds (repeatable)",
    )
    parser.add_argument("--title", help="name of the proposal")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="only crawl, and list the pages and skipped URLs",
    )
    parser.add_argument("--compact", action="store_true", help="one line of JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.subject and not args.dry_run:
        parser.error("give --subject (or --dry-run to only crawl)")
    try:
        cache = crawl.Cache(
            args.cache, max_age=timedelta(0) if args.refresh else crawl.MAX_AGE
        )
        sites = crawl.read_sites(args.sites.read_text()) if args.sites else []
        crawler = crawl.Crawler(
            max_depth=args.link_depth,
            max_pages=args.max_pages,
            domains=args.domain,
            delay=args.delay,
            cache=cache,
        )
        if args.dry_run and not args.subject:
            if sites and any("{}" in s for s in sites):
                raise ValueError("a site list with {} needs --subject")
            result = _dry_run(crawler, args.seeds + sites)
        else:
            result = _run(args, sites, crawler)
    except (MiningUnavailable, ValueError, LookupError, OSError) as e:
        print(f"hominy-crawl: {e}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=None if args.compact else 2, default=str)
    print()
    return 0


def _dry_run(crawler: crawl.Crawler, seeds: list[str]) -> dict:
    if not seeds:
        raise ValueError("nowhere to start: give URLs")
    pages, skipped = [], []
    for got in crawler.crawl(seeds):
        if isinstance(got, crawl.Skipped):
            skipped.append(got.to_dict())
        else:
            pages.append(got.to_dict() | {"links": len(got.links)})
    return {"pages": pages, "skipped": skipped, "requests": crawler.requests}


def _run(args, sites: list[str], crawler: crawl.Crawler) -> dict:
    from sqlalchemy.exc import OperationalError

    from hominy.main import registry  # noqa: F401  (configures every model)
    from hominy.main.db import SessionLocal

    with SessionLocal() as session:
        try:
            if args.dry_run:
                from hominy.mining.subject import load_subject
                from hominy.proposal.api import _scope

                project, subjects = _scope(session, args.subject, args.project)
                seeds = list(args.seeds)
                if not args.no_graph:
                    seeds += crawl.seed_urls(session, subjects, project)
                usernames = [
                    v
                    for s in subjects
                    if s.type != "project"
                    for k, v in load_subject(session, s.uuid).identifiers
                    if k == "username"
                ]
                return _dry_run(crawler, seeds + crawl.site_urls(sites, usernames))
            from hominy.proposal.api import propose_crawl

            proposal = propose_crawl(
                session,
                args.subject,
                seeds=args.seeds,
                sites=sites,
                from_graph=not args.no_graph,
                mode=args.mode,
                depth=args.depth,
                kinds=args.kind,
                project_uuid=args.project,
                save=args.save,
                title=args.title,
                crawler=crawler,
            )
        except OperationalError as e:
            raise LookupError(f"can't read the database ({e.orig})") from None
    crawled = proposal["input"]["crawl"]
    return {
        "uuid": proposal["uuid"],
        "title": proposal["title"],
        "items": len(proposal["items"]),
        "pages": crawled["pages"],
        "skipped": crawled["skipped"],
        "requests": crawled["requests"],
    }


if __name__ == "__main__":
    sys.exit(main())

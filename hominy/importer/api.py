"""Import results from username-search tools.

Supported:

- Maigret JSON reports (``maigret --json simple`` or ``--json ndjson``)
- Sherlock CSV (``sherlock --csv``) and plain text (the default
  ``<username>.txt``, one profile URL per line)

Each found account becomes an Account on a Platform (both found or created
by name), with a username Identifier and a Source recording the tool, the
profile URL and when it was retrieved. Importing the same report again reuses
the existing records and just adds another Source.

    from hominy.importer.api import import_maigret

    with SessionLocal() as session, open("report_jd.json") as f:
        result = import_maigret(session, f.read(), project_uuid=case["uuid"])
"""

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.identifier.api import find_or_create_identifier
from hominy.identifier.models import Identifier
from hominy.main import api as base
from hominy.main.models import Element
from hominy.person.models import Person
from hominy.project.api import add_members
from hominy.project.models import Project
from hominy.webpage.api import find_or_create_platform
from hominy.webpage.models import Account

CLAIMED = "claimed"


class ImportFormatError(base.InvalidValueError):
    """The report couldn't be parsed."""


@dataclass
class Found:
    """One account a tool reported."""

    site: str
    username: str
    url_user: str | None = None
    url_main: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class _Import:
    session: Session
    tool: str
    retrieved_at: datetime
    confidence: float | None
    project: Project | None
    person: Person | None
    accounts_created: int = 0
    platforms_created: int = 0
    touched: list[Element] = field(default_factory=list)
    accounts: list[Account] = field(default_factory=list)

    def add(self, found: Found) -> None:
        session = self.session
        platform = find_or_create_platform(session, found.site, url=found.url_main)
        new_platform = platform.id is None
        identifier: Identifier = find_or_create_identifier(
            session, "username", found.username
        )
        session.flush()
        self.platforms_created += new_platform

        account = session.scalar(
            select(Account).where(
                Account.platform_id == platform.id,
                Account.identifier_id == identifier.id,
            )
        )
        if account is None:
            account = Account(
                name=identifier.value,
                platform=platform,
                identifier=identifier,
                url=found.url_user,
            )
            session.add(account)
            self.accounts_created += 1
        elif not account.url:
            account.url = found.url_user
        if self.person is not None and account.person is None:
            account.person = self.person

        description = f"Found by {self.tool}"
        if found.extra:
            details = ", ".join(f"{k}={v}" for k, v in found.extra.items())
            description += f" ({details})"
        account.add_source(
            url=found.url_user,
            retrieved_at=self.retrieved_at,
            confidence=self.confidence,
            description=description,
        )
        self.accounts.append(account)
        self.touched += [platform, identifier, account]

    def finish(self) -> dict:
        if self.project is not None:
            add_members(self.project, dict.fromkeys(self.touched))
        self.session.commit()
        accounts = list(dict.fromkeys(self.accounts))
        identifiers = dict.fromkeys(a.identifier for a in accounts)
        return {
            "tool": self.tool,
            "accounts_found": len(self.accounts),
            "accounts_created": self.accounts_created,
            "platforms_created": self.platforms_created,
            "account_uuids": [a.uuid for a in accounts],
            "identifier_uuids": [i.uuid for i in identifiers],
        }


def _start(
    session: Session,
    tool: str,
    project_uuid: UUID | str | None,
    person_uuid: UUID | str | None,
    retrieved_at: datetime | None,
    confidence: float | None,
) -> _Import:
    if confidence is not None and not 0 <= confidence <= 1:
        raise base.InvalidValueError("confidence must be between 0 and 1")
    if retrieved_at is not None and retrieved_at.tzinfo is None:
        raise base.InvalidValueError("retrieved_at must be timezone-aware")
    project = person = None
    if project_uuid is not None:
        project = base.get_element(session, Project, project_uuid)
    if person_uuid is not None:
        person = base.get_element(session, Person, person_uuid)
    return _Import(
        session=session,
        tool=tool,
        retrieved_at=retrieved_at or datetime.now(UTC),
        confidence=confidence,
        project=project,
        person=person,
    )


def _text(report: str | bytes) -> str:
    if isinstance(report, bytes):
        report = report.decode("utf-8-sig")
    return report.strip()


#
# Maigret
#


def parse_maigret(report: str | bytes) -> list[Found]:
    """Claimed accounts from a Maigret ``simple`` or ``ndjson`` JSON report."""
    text = _text(report)
    try:
        data = json.loads(text) if text else {}
        if isinstance(data, dict) and all(isinstance(v, dict) for v in data.values()):
            entries = [{"sitename": k, **v} for k, v in data.items()]
        else:
            raise ValueError
    except ValueError:
        try:
            entries = [json.loads(line) for line in text.splitlines() if line.strip()]
        except ValueError:
            raise ImportFormatError("not a Maigret JSON report") from None
    found = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ImportFormatError("not a Maigret JSON report")
        status = entry.get("status") or {}
        if not isinstance(status, dict):
            status = {"status": status}
        if str(status.get("status", "")).lower() != CLAIMED:
            continue
        username = status.get("username") or entry.get("username")
        site = entry.get("sitename") or status.get("site_name")
        if not username or not site:
            continue
        extra = {
            k: v for k, v in (status.get("ids") or {}).items() if v not in (None, "")
        }
        found.append(
            Found(
                site=site,
                username=username,
                url_user=status.get("url") or entry.get("url_user"),
                url_main=entry.get("url_main"),
                extra=extra,
            )
        )
    return found


def import_maigret(
    session: Session,
    report: str | bytes,
    *,
    project_uuid: UUID | str | None = None,
    person_uuid: UUID | str | None = None,
    retrieved_at: datetime | None = None,
    confidence: float | None = None,
) -> dict:
    """Import the claimed accounts in a Maigret JSON report.

    ``project_uuid`` adds the accounts, platforms and identifiers to a
    Project; ``person_uuid`` sets the owner of accounts that have none.
    ``retrieved_at`` defaults to now. Extra profile data Maigret extracted
    (full name, user id...) goes into the Source description.
    """
    run = _start(
        session, "Maigret", project_uuid, person_uuid, retrieved_at, confidence
    )
    for found in parse_maigret(report):
        run.add(found)
    return run.finish()


#
# Sherlock
#

SHERLOCK_CSV_HEADER = ["username", "name", "url_main", "url_user", "exists"]


def _site_from_url(url: str) -> str:
    host = urlsplit(url).hostname or url
    return host.removeprefix("www.")


def parse_sherlock(report: str | bytes, username: str | None = None) -> list[Found]:
    """Claimed accounts from Sherlock CSV output, or from its text output (one
    URL per line; needs ``username``, which Sherlock only puts in the file
    name)."""
    text = _text(report)
    first = text.splitlines()[0] if text else ""
    if first.replace(" ", "").startswith("username,name,url_main"):
        rows = csv.DictReader(io.StringIO(text))
        return [
            Found(
                site=row["name"],
                username=row["username"],
                url_user=row.get("url_user") or None,
                url_main=row.get("url_main") or None,
            )
            for row in rows
            if (row.get("exists") or "").strip().lower() == CLAIMED
        ]

    if not username:
        raise ImportFormatError(
            "Sherlock text output doesn't include the username; pass username="
        )
    found = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(("http://", "https://")):
            continue  # e.g. "Total Websites Username Detected On : 3"
        parts = urlsplit(line)
        found.append(
            Found(
                site=_site_from_url(line),
                username=username,
                url_user=line,
                url_main=f"{parts.scheme}://{parts.netloc}",
            )
        )
    return found


def import_sherlock(
    session: Session,
    report: str | bytes,
    *,
    username: str | None = None,
    project_uuid: UUID | str | None = None,
    person_uuid: UUID | str | None = None,
    retrieved_at: datetime | None = None,
    confidence: float | None = None,
) -> dict:
    """Import the claimed accounts in Sherlock CSV or text output.

    For text output, give ``username`` (Sherlock names the file after it);
    platforms are then named after the site's host, e.g. ``github.com``.
    Other arguments are as for ``import_maigret``.
    """
    found = parse_sherlock(report, username=username)
    run = _start(
        session, "Sherlock", project_uuid, person_uuid, retrieved_at, confidence
    )
    for item in found:
        run.add(item)
    return run.finish()

"""Import results from username-search tools.

Supported:

- Maigret JSON reports (``maigret --json simple`` or ``--json ndjson``)
- Sherlock CSV (``sherlock --csv``) and plain text (the default
  ``<username>.txt``, one profile URL per line)

Each found account becomes an Account on a Platform (both found or created
by name), with a username Identifier and a Source recording the tool, the
profile URL and when it was retrieved. Importing the same report again reuses
the existing records and just adds another Source.

All the accounts in one report share one username Identifier: a username
search finds one person's accounts. It's reused across imports for the same
person (or for accounts with no owner, without a person), but never taken
over from someone else's accounts: people only share an identifier node when
there's evidence they share it.

Without a person, the accounts of one username get an Unknown owner (#88):
one placeholder for whoever is behind that username, shared by its accounts
and reused across imports. Importing again for a person makes that person
the owner instead, and deletes the Unknown if nothing else hangs off it.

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

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hominy.identifier.api import find_or_create_identifier
from hominy.identifier.models import Identifier, normalize
from hominy.main import api as base
from hominy.main.models import Element
from hominy.person.models import Person
from hominy.project.api import add_members
from hominy.project.models import Project
from hominy.unknown.models import Unknown
from hominy.webpage.api import find_or_create_platform
from hominy.webpage.models import Account, Platform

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


def _usernames(value: str):
    """Ids of the username Identifiers with this (normalized) value."""
    return select(Identifier.id).where(
        Identifier.kind == "username", Identifier.value == value
    )


@dataclass
class _Import:
    session: Session
    tool: str
    retrieved_at: datetime
    confidence: float | None
    project: Project
    person: Person | None
    accounts_created: int = 0
    platforms_created: int = 0
    touched: list[Element] = field(default_factory=list)
    accounts: list[Account] = field(default_factory=list)

    identifiers: dict[str, Identifier] = field(default_factory=dict)
    #: The Unknown owner of each username's accounts (imports without a person).
    unknowns: dict[str, Unknown] = field(default_factory=dict)
    #: Unknowns that lost accounts to the person; deleted if left bare.
    replaced: list[Unknown] = field(default_factory=list)

    def unknown_owner(self, value: str, identifier: Identifier) -> Unknown:
        """The Unknown standing for whoever is behind username ``value``:
        one already owning an account with this identifier in the project,
        or a new one."""
        if value not in self.unknowns:
            from hominy.project.models import project_element as pe

            accounts = Account.__table__
            unknown = self.session.scalar(
                select(Unknown)
                .where(
                    Unknown.id.in_(
                        select(accounts.c.unknown_owner_id).where(
                            accounts.c.identifier_id == identifier.id
                        )
                    ),
                    Unknown.id.in_(
                        select(pe.c.element_id).where(
                            pe.c.project_id == self.project.id
                        )
                    ),
                )
                .order_by(Unknown.id)
            )
            if unknown is None:
                unknown = Unknown(
                    description=f"Whoever uses the username {value!r} "
                    f"(found by {self.tool})",
                    projects=[self.project],
                )
                self.session.add(unknown)
            self.unknowns[value] = unknown
        return self.unknowns[value]

    def seed(self, found: list[Found]) -> None:
        """Reuse the username identifiers of accounts this person (or nobody,
        without a person) already has on the report's sites, so that one
        username in a report stays one node across imports."""
        from hominy.project.models import project_element as pe

        sites = {f.site.lower() for f in found}
        owner = (
            Account.person_id == self.person.id
            if self.person is not None
            else Account.person_id.is_(None) & Account.organization_id.is_(None)
        )
        for username in dict.fromkeys(f.username for f in found):
            value = normalize("username", username)[1]
            if value in self.identifiers:
                continue
            identifier_id = self.session.scalar(
                select(Account.identifier_id)
                .where(
                    Account.identifier_id.in_(_usernames(value)),
                    Account.platform_id.in_(
                        select(Platform.id).where(func.lower(Platform.name).in_(sites))
                    ),
                    owner,
                    Account.id.in_(
                        select(pe.c.element_id).where(
                            pe.c.project_id == self.project.id
                        )
                    ),
                )
                .order_by(Account.identifier_id)
            )
            identifier = identifier_id and self.session.get(Identifier, identifier_id)
            if identifier is not None:
                self.identifiers[value] = identifier

    def add(self, found: Found) -> None:
        session = self.session
        platform = find_or_create_platform(
            session, found.site, self.project, url=found.url_main
        )
        new_platform = platform.id is None
        session.flush()
        self.platforms_created += new_platform
        value = normalize("username", found.username)[1]

        # The same username on the same platform is the same account, whoever
        # it belongs to.
        account = session.scalar(
            select(Account)
            .where(
                Account.platform_id == platform.id,
                Account.identifier_id.in_(_usernames(value)),
            )
            .order_by(Account.id)
        )
        if account is not None:
            identifier = account.identifier
            ownerless = account.person is None and account.organization is None
            if ownerless or (self.person and account.person is self.person):
                self.identifiers.setdefault(value, identifier)
        else:
            # One username across the sites of one report is one person's.
            identifier = self.identifiers.get(value)
            if identifier is None:
                identifier = find_or_create_identifier(
                    session, "username", value, [self.project], owner=self.person
                )
                self.identifiers[value] = identifier
        if account is None:
            account = Account(
                name=identifier.value,
                platform=platform,
                identifier=identifier,
                url=found.url_user,
                projects=[self.project],
            )
            session.add(account)
            self.accounts_created += 1
        elif not account.url:
            account.url = found.url_user
        if self.person is not None and account.person is None:
            if account.unknown_owner is not None:
                self.replaced.append(account.unknown_owner)
                account.unknown_owner = None
            account.person = self.person
        elif (
            self.person is None
            and account.person is None
            and account.organization is None
            and account.unknown_owner is None
        ):
            account.unknown_owner = self.unknown_owner(value, account.identifier)

        description = f"Found by {self.tool}"
        if found.extra:
            details = ", ".join(f"{k}={v}" for k, v in found.extra.items())
            description += f" ({details})"
        account.add_source(
            url=found.url_user,
            retrieved_at=self.retrieved_at,
            confidence=self.confidence,
            description=description,
            method=f"import:{self.tool.lower()}",
        )
        self.accounts.append(account)
        self.touched += [platform, identifier, account]
        if account.unknown_owner is not None:
            self.touched.append(account.unknown_owner)

    def finish(self) -> dict:
        self.session.flush()
        for unknown in dict.fromkeys(self.replaced):
            if _bare(self.session, unknown):
                self.session.delete(unknown)
        touched = list(dict.fromkeys(self.touched))
        add_members(self.project, touched)
        base.save(self.session, None, *touched)
        accounts = list(dict.fromkeys(self.accounts))
        identifiers = dict.fromkeys(a.identifier for a in accounts)
        return {
            "tool": self.tool,
            "accounts_found": len(self.accounts),
            "accounts_created": self.accounts_created,
            "platforms_created": self.platforms_created,
            "account_uuids": [a.uuid for a in accounts],
            "identifier_uuids": [i.uuid for i in identifiers],
            "unknown_uuids": list(
                dict.fromkeys(a.unknown_owner.uuid for a in accounts if a.unknown_owner)
            ),
        }


def _bare(session: Session, unknown: Unknown) -> bool:
    """Whether nothing hangs off an Unknown: no accounts, relationships,
    notes, sources or data files."""
    from hominy.relationship.models import Relationship

    session.refresh(unknown)
    linked = session.scalar(
        select(func.count())
        .select_from(Relationship)
        .where(
            (Relationship.from_id == unknown.id) | (Relationship.to_id == unknown.id)
        )
    )
    return not (
        linked
        or unknown.owned_accounts
        or unknown.hosted_accounts
        or unknown.notes
        or unknown.sources
        or unknown.datafiles
    )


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
    if project_uuid is None:
        raise base.MissingFieldError("an import needs a project (project_uuid)")
    project = base.get_element(session, Project, project_uuid)
    person = None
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

    Everything goes into the Project ``project_uuid`` (required): platforms
    and identifiers are matched within that project. ``person_uuid`` (in the
    same project) sets the owner of accounts that have none.
    ``retrieved_at`` defaults to now. Extra profile data Maigret extracted
    (full name, user id...) goes into the Source description.
    """
    run = _start(
        session, "Maigret", project_uuid, person_uuid, retrieved_at, confidence
    )
    found = parse_maigret(report)
    run.seed(found)
    for item in found:
        run.add(item)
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
    run.seed(found)
    for item in found:
        run.add(item)
    return run.finish()


#
# Data sets (hominy's own JSON format, used for the example data)
#

#: Element types a data set can hold, in an order where every reference
#: points to something already created.
DATASET_TYPES = (
    "place",
    "event",
    "webpage",
    "organization",
    "platform",
    "identifier",
    "person",
    "account",
    "datafile",
)
#: Fields that name another element of the data set by its key.
DATASET_REFS = ("webpage", "user_webpage", "organization", "platform", "person")
#: Types matched to a record with the same name in the same data set instead
#: of being created again. (Each identifier key is its own node: accounts
#: with the same username and owner share one.)
DATASET_SHARED = ("place", "organization", "platform")


def _dataset_creators() -> dict:
    # Imported here: these packages build on hominy.main and the importer
    # shouldn't make them load in a different order.
    from hominy.datafile.api import create_datafile
    from hominy.event.api import create_event
    from hominy.organization.api import create_organization, request_organizations
    from hominy.person.api import create_person
    from hominy.place.api import create_place, request_places
    from hominy.webpage.api import (
        create_account,
        create_platform,
        create_webpage,
        request_platforms,
    )

    return {
        "place": (create_place, request_places),
        "event": (create_event, None),
        "webpage": (create_webpage, None),
        "organization": (create_organization, request_organizations),
        "platform": (create_platform, request_platforms),
        "person": (create_person, None),
        "account": (create_account, None),
        "datafile": (create_datafile, None),
    }


def _delete_project_contents(session: Session, project_uuid: UUID) -> None:
    """Delete a project and everything in it (used to undo a failed load)."""
    from hominy.project.models import Project

    session.rollback()
    project = base.get_element(session, Project, project_uuid)
    for element in list(project.elements):
        session.delete(element)
    session.flush()
    session.delete(project)
    session.commit()
    session.expire_all()


def _with_time(source: dict) -> dict:
    source = dict(source)
    when = source.get("retrieved_at")
    if isinstance(when, str):
        parsed = datetime.fromisoformat(when)
        source["retrieved_at"] = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return source


def import_dataset(session: Session, data: dict | str | bytes) -> dict:
    """Load a data set: a Project and the elements and relationships in it.

    ``data`` is a dict, or JSON text, shaped like::

        {
          "project": {"name": "Example: ...", "description": "..."},
          "elements": {
            "ruth": {"type": "person", "name": "Ruth", "sex": "f",
                     "notes": ["..."], "sources": [{"url": "...", ...}]},
            "pgh": {"type": "place", "name": "Pittsburgh, PA", "city": ...},
            "wedding": {"type": "event", "name": "Wedding", "start": "1956-06",
                        "approximate": true},
            "acct": {"type": "account", "username": "ruthb",
                     "platform": "reddit", "person": "ruth"},
            ...
          },
          "kinds": [
            {"name": "mentors", "from_types": ["person"],
             "to_types": ["person"], "undirected": false}
          ],
          "relationships": [
            {"from": "ruth", "kind": "lived_in", "to": "pgh",
             "start_date": "1955-06-01", "notes": [...], "sources": [...]}
          ]
        }

    ``kinds`` (optional) are custom relationship kinds the file uses; any
    not in the database yet are added (kinds are shared by every project).
    Element keys are only used inside the file. Each element takes the fields
    of its type's ``*In`` schema, with references (``person``, ``platform``,
    ``organization``, ``webpage``, ``user_webpage``) given as keys. Every
    element goes into the new project; data sets never share records.
    A project with the same name raises ``DuplicateError``: the data set is
    already loaded. If anything fails, nothing is left behind.

    Returns ``{"project_uuid": ..., "elements": {key: uuid},
    "relationships": count}``.
    """
    from hominy.identifier.api import create_identifier
    from hominy.project.api import create_project, request_projects
    from hominy.relationship.api import (
        create_relationship,
        create_relationship_kind,
        delete_relationship_kind,
        request_kind_rule,
    )

    if isinstance(data, str | bytes):
        data = json.loads(data)
    project_values = dict(data["project"])
    name = project_values["name"]
    if any(p["name"] == name for p in request_projects(session, q=name, limit=1000)):
        raise base.DuplicateError(f"project {name!r} already exists")

    creators = _dataset_creators()
    elements: dict[str, dict] = data.get("elements", {})
    unknown = {v.get("type") for v in elements.values()} - set(DATASET_TYPES)
    if unknown:
        raise base.InvalidValueError(f"unknown element types: {sorted(unknown)}")
    project = create_project(session, **project_values)
    uuids: dict[str, UUID] = {}

    def ref(key: str, field_name: str) -> UUID:
        if key not in uuids:
            raise base.InvalidReferenceError(f"{field_name}: no element {key!r}")
        return uuids[key]

    def annotate(uuid: UUID, values: dict) -> None:
        for text in values.get("notes", []):
            base.create_note(session, uuid, text)
        for source in values.get("sources", []):
            base.create_source(session, uuid, **_with_time(source))

    new_kinds = []
    try:
        for spec in data.get("kinds", []):
            if request_kind_rule(session, spec["name"]) is None:
                new_kinds.append(create_relationship_kind(session, **spec)["name"])
        for type_ in DATASET_TYPES:
            for key, spec in elements.items():
                if spec["type"] != type_:
                    continue
                values = {
                    k: v
                    for k, v in spec.items()
                    if k not in ("type", "notes", "sources")
                }
                values["project_uuids"] = [project["uuid"]]
                for field_name in DATASET_REFS:
                    if field_name in values:
                        values[f"{field_name}_uuid"] = ref(values.pop(field_name), key)
                if type_ == "identifier":
                    uuid = create_identifier(session, **values)["uuid"]
                else:
                    create, _request_many = creators[type_]
                    match = None
                    if type_ in DATASET_SHARED:
                        match = next(
                            (
                                r
                                for r in base.request_elements(
                                    session,
                                    q=values["name"],
                                    type=type_,
                                    project_uuid=project["uuid"],
                                )
                                if r["name"].lower() == values["name"].lower()
                            ),
                            None,
                        )
                    uuid = match["uuid"] if match else create(session, **values)["uuid"]
                uuids[key] = uuid
                annotate(uuid, spec)

        count = 0
        for spec in data.get("relationships", []):
            values = {
                k: v
                for k, v in spec.items()
                if k not in ("from", "to", "notes", "sources")
            }
            rel = create_relationship(
                session,
                from_uuid=ref(spec["from"], "relationship from"),
                to_uuid=ref(spec["to"], "relationship to"),
                **values,
            )
            annotate(rel["uuid"], spec)
            count += 1
    except Exception:
        # Don't leave half a data set behind.
        _delete_project_contents(session, project["uuid"])
        for kind in new_kinds:
            delete_relationship_kind(session, kind)
        raise
    return {"project_uuid": project["uuid"], "elements": uuids, "relationships": count}

"""The element types shown in the web UI, and how each one is listed.

Each ``UIType`` points at the CRUD functions in that type's ``api.py``; the
UI never touches the models directly.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from hominy.datafile import api as datafile_api
from hominy.event import api as event_api
from hominy.identifier import api as identifier_api
from hominy.main.api import Resource
from hominy.organization import api as organization_api
from hominy.person import api as person_api
from hominy.place import api as place_api
from hominy.project import api as project_api
from hominy.relationship import api as relationship_api
from hominy.unknown import api as unknown_api
from hominy.webpage import api as webpage_api


@dataclass
class Column:
    """A library table column: a field of the record dict, shown as text or,
    for ``*_uuid`` fields, as a link to the referenced element."""

    label: str
    key: str


@dataclass
class UIType:
    type: str  # Element.type, e.g. "person"
    plural: str  # URL segment, e.g. "people"
    label: str  # "Person"
    label_plural: str  # "People"
    resource: Resource
    create: Callable
    request_one: Callable
    request_many: Callable
    update: Callable
    delete: Callable
    columns: list[Column] = field(default_factory=list)
    blurb: str = ""
    #: Extra list filter: a query parameter passed through to request_many,
    #: with suggested values.
    filter_param: str | None = None


def _ui_type(type_, plural, label, label_plural, module, resource, stem, many, **kw):
    return UIType(
        type=type_,
        plural=plural,
        label=label,
        label_plural=label_plural,
        resource=resource,
        create=getattr(module, f"create_{stem}"),
        request_one=getattr(module, f"request_{stem}"),
        request_many=getattr(module, f"request_{many}"),
        update=getattr(module, f"update_{stem}"),
        delete=getattr(module, f"delete_{stem}"),
        **kw,
    )


TYPES: list[UIType] = [
    _ui_type(
        "person", "people", "Person", "People",
        person_api, person_api.PERSON, "person", "people",
        columns=[Column("Full name", "fullname"), Column("Sex", "sex")],
        blurb="Humans in the world.",
    ),
    _ui_type(
        "organization", "organizations", "Organization", "Organizations",
        organization_api, organization_api.ORGANIZATION,
        "organization", "organizations",
        columns=[Column("Website", "webpage_uuid")],
        blurb="Businesses, non-profits, clubs, forums.",
    ),
    _ui_type(
        "place", "places", "Place", "Places",
        place_api, place_api.PLACE, "place", "places",
        columns=[
            Column("City", "city"),
            Column("State", "state"),
            Column("Country", "country"),
        ],
        blurb="Physical locations.",
    ),
    _ui_type(
        "event", "events", "Event", "Events",
        event_api, event_api.EVENT, "event", "events",
        columns=[Column("Start", "start"), Column("End", "end")],
        blurb="Things that happened, and when.",
    ),
    _ui_type(
        "account", "accounts", "Account", "Accounts",
        webpage_api, webpage_api.ACCOUNT, "account", "accounts",
        columns=[
            Column("Platform", "platform_uuid"),
            Column("Username", "identifier_uuid"),
            Column("Person", "person_uuid"),
            Column("Organization", "organization_uuid"),
        ],
        blurb="Usernames on online platforms.",
    ),
    _ui_type(
        "identifier", "identifiers", "Identifier", "Identifiers",
        identifier_api, identifier_api.IDENTIFIER, "identifier", "identifiers",
        columns=[Column("Kind", "kind"), Column("Value", "value")],
        blurb="Emails, phone numbers, usernames, domains...",
        filter_param="kind",
    ),
    _ui_type(
        "platform", "platforms", "Platform", "Platforms",
        webpage_api, webpage_api.PLATFORM, "platform", "platforms",
        columns=[
            Column("Profile URL", "profile_url"),
            Column("Organization", "organization_uuid"),
        ],
        blurb="Online services where accounts live.",
    ),
    _ui_type(
        "webpage", "webpages", "Webpage", "Webpages",
        webpage_api, webpage_api.WEBPAGE, "webpage", "webpages",
        columns=[Column("URL", "url")],
        blurb="Single pages or websites.",
    ),
    _ui_type(
        "unknown", "unknowns", "Unknown", "Unknowns",
        unknown_api, unknown_api.UNKNOWN, "unknown", "unknowns",
        columns=[Column("Description", "description")],
        blurb="Placeholders for things not yet identified: targets to look into.",
    ),
    _ui_type(
        "relationship", "relationships", "Relationship", "Relationships",
        relationship_api, relationship_api.RELATIONSHIP,
        "relationship", "relationships",
        columns=[
            Column("From", "from_uuid"),
            Column("Kind", "kind"),
            Column("To", "to_uuid"),
            Column("Start", "start_date"),
            Column("End", "end_date"),
        ],
        blurb="Typed, dated links between any two elements.",
        filter_param="kind",
    ),
    _ui_type(
        "project", "projects", "Project", "Projects",
        project_api, project_api.PROJECT, "project", "projects",
        blurb="Investigations grouping related elements.",
    ),
    _ui_type(
        "datafile", "datafiles", "Data file", "Data files",
        datafile_api, datafile_api.DATAFILE, "datafile", "datafiles",
        columns=[Column("Path", "path")],
        blurb="Screenshots, exports and documents on disk.",
    ),
]  # fmt: skip

BY_PLURAL: dict[str, UIType] = {t.plural: t for t in TYPES}
BY_TYPE: dict[str, UIType] = {t.type: t for t in TYPES}


def type_of_model(model) -> str:
    """Element type string of a model class, e.g. Person -> "person"."""
    return model.__mapper__.polymorphic_identity

"""Form fields for creating and editing elements, built from each type's
``*In`` schema, and parsing of submitted forms back into CRUD values."""

import datetime as dt
import typing
from dataclasses import dataclass, field
from types import UnionType
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session

from hominy.identifier.models import KNOWN_KINDS
from hominy.main.api import InvalidValueError
from hominy.main.models import Element
from hominy.relationship import kinds as rel_kinds
from hominy.relationship.api import kind_rules
from hominy.ui.types import BY_TYPE, UIType, type_of_model

#: Most fields are free text; these get other widgets.
TEXTAREAS = {"description"}
#: Managed on the detail page (projects: chosen separately on create).
SKIP = {"element_uuids", "identifier_uuid", "project_uuids"}


@dataclass
class FormField:
    name: str
    label: str
    widget: str = "text"  # text, textarea, number, date, checkbox, select, element
    help: str | None = None
    required: bool = False
    options: list[tuple[str, str]] = field(default_factory=list)  # select
    suggestions: list[str] = field(default_factory=list)  # datalist
    target_type: str | None = None  # select: element type of the options
    #: element: the relationship end ("from"/"to") the picked element fills;
    #: the picker then only offers types the chosen kind allows there.
    pick_end: str | None = None
    step: str | None = None  # number


def _base_type(annotation):
    """``float | None`` -> ``float``."""
    if isinstance(annotation, UnionType) or typing.get_origin(annotation) is (
        typing.Union
    ):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return args[0] if args else str
    return annotation


def _label(name: str) -> str:
    return name.removesuffix("_uuid").replace("_", " ").capitalize()


def _option_label(record: dict) -> str:
    """How a reference choice is listed: its name, else a short id (an
    unnamed Unknown also gets its description, to tell them apart)."""
    if record.get("name"):
        return record["name"]
    label = str(record["uuid"])[:8]
    if record.get("type") == "unknown":
        label = f"? {label}"
        if record.get("description"):
            label += f" ({record['description'][:60]})"
    return label


def relationship_kinds(
    session: Session, this_type: str | None = None, other_type: str | None = None
) -> list[str]:
    """Kinds to suggest, built-in and custom: those an element of
    ``this_type`` can take part in (with ``other_type`` at the other end,
    if given), or all of them without ``this_type``."""
    rules = kind_rules(session)
    if this_type is None:
        return sorted(rules)
    return rel_kinds.kind_names_for(rules, this_type, other_type)


def kind_options(session: Session, this_type: str) -> list[tuple[str, str]]:
    """``(kind, hint)`` suggestions for an element of ``this_type``, the
    hint saying which way the kind goes and what's at the other end,
    e.g. ``("parent_of", "this → person")``."""
    rules = kind_rules(session)
    options = []
    for k in rel_kinds.kinds_for(rules, this_type):
        rule = rules[k["kind"]]
        if rule.undirected:
            hint = f"this — {_type_list(rule.to_types)}"
        elif k["direction"] == "from":
            hint = f"this → {_type_list(rule.to_types)}"
        else:
            hint = f"{_type_list(rule.from_types)} → this"
        options.append((k["kind"], hint))
    return options


def _type_list(types) -> str:
    if set(types) == rel_kinds.ANY:
        return "anything"
    return ", ".join(sorted(types))


def form_fields(
    session: Session, uitype: UIType, projects: list[UUID] | None = None
) -> list[FormField]:
    """Fields for this type's create/edit form, in display order. With
    ``projects``, reference choices are limited to elements in those
    projects (linked elements must share a project)."""
    scope = set(projects) if projects is not None else None
    resource = uitype.resource
    fields = []
    for name, info in resource.schema_in.model_fields.items():
        if name in SKIP or name in resource.list_refs:
            continue
        f = FormField(
            name=name,
            label=_label(name),
            help=info.description,
            required=name in resource.required,
        )
        base = _base_type(info.annotation)
        if name in resource.refs:
            _attr, model = resource.refs[name]
            if model is Element:
                f.widget = "element"
            else:
                f.widget = "select"
                f.target_type = type_of_model(model)
                target = BY_TYPE[f.target_type]
                f.options = [
                    (str(r["uuid"]), _option_label(r))
                    for r in target.request_many(session, limit=1000)
                    if scope is None or scope & set(r.get("project_uuids", []))
                ]
        elif name in TEXTAREAS:
            f.widget = "textarea"
        elif base is float:
            f.widget = "number"
            f.step = "any"
        elif base is dt.date:
            f.widget = "date"
        elif base is bool:
            f.widget = "checkbox"
        if name == "url":
            f.label = "URL"
        elif name == "profile_url":
            f.label = "Profile URL"
        if uitype.type == "identifier" and name == "kind":
            f.suggestions = list(KNOWN_KINDS)
            f.help = None
        if uitype.type == "relationship" and name == "kind":
            f.suggestions = relationship_kinds(session)
            f.help = None
        if uitype.type == "relationship" and name in ("from_uuid", "to_uuid"):
            f.pick_end = name.removesuffix("_uuid")
        fields.append(f)
    # Description last: it's the longest.
    fields.sort(key=lambda f: f.name == "description")
    return fields


def record_values(record: dict) -> dict[str, str]:
    """A record dict as form values (strings, empty for None)."""
    return {k: "" if v is None else str(v) for k, v in record.items()}


def parse_form(fields: list[FormField], form, creating: bool) -> dict:
    """Submitted form -> keyword arguments for the CRUD create/update
    function. Empty inputs mean None; on create they're left out."""
    values = {}
    for f in fields:
        raw = form.get(f.name)
        if f.widget == "checkbox":
            # An unticked box isn't sent at all.
            values[f.name] = raw is not None
            continue
        if raw is None:
            continue
        raw = str(raw).strip()
        if raw == "":
            if not creating:
                values[f.name] = None
            continue
        values[f.name] = raw
    return values


def error_message(exc: Exception) -> str:
    """Readable text for a CRUD or validation error."""
    if isinstance(exc, ValidationError):
        parts = []
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"] if p != "__root__")
            msg = err["msg"].removeprefix("Value error, ")
            parts.append(f"{_label(loc)}: {msg}" if loc else msg)
        return "; ".join(parts)
    return str(exc)


FORM_ERRORS = (InvalidValueError, ValueError, LookupError)


def parse_uuid(value) -> UUID | None:
    try:
        return UUID(str(value).strip()) if value else None
    except ValueError:
        raise InvalidValueError(f"not a valid id: {value!r}") from None


def parse_datetime(value) -> dt.datetime | None:
    """``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM`` from a form, as UTC."""
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise InvalidValueError(f"not a valid date: {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed


#: Default relationship for the "add linked" dialog (each one allowed by
#: ``hominy.relationship.kinds``):
#: (new type, viewed type) -> (kind, direction). Direction "to" means
#: new --kind--> viewed; "from" means viewed --kind--> new.
LINK_DEFAULTS = {
    ("person", "person"): ("knows", "to"),
    ("person", "organization"): ("member_of", "to"),
    ("person", "place"): ("lives_at", "to"),
    ("organization", "person"): ("member_of", "from"),
    ("place", "person"): ("lives_at", "from"),
    ("place", "organization"): ("located_at", "from"),
    ("event", "person"): ("attended", "from"),
    ("event", "organization"): ("participated_in", "from"),
    ("event", "place"): ("occurred_at", "to"),
    ("event", "event"): ("led_to", "from"),
    ("person", "event"): ("attended", "to"),
    ("organization", "event"): ("participated_in", "to"),
    ("place", "event"): ("occurred_at", "from"),
    ("identifier", "person"): ("uses", "from"),
    ("identifier", "organization"): ("uses", "from"),
}

"""CRUD functions for Event, and timelines of the events an element is
linked to."""

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hominy.event import schemas
from hominy.event.models import Event
from hominy.main import api as base
from hominy.main.dates import is_before, sort_key
from hominy.main.models import Element

#
# Event
#


def _prepare(obj: Event, data: dict) -> dict:
    start = data.get("start", obj.start)
    end = data.get("end", obj.end)
    if end and not start:
        raise base.InvalidValueError("an event with an end needs a start")
    if start and end and is_before(end, start):
        raise base.InvalidValueError("end is before start")
    if "approximate" in data and data["approximate"] is None:
        data["approximate"] = False
    return data


EVENT = base.Resource(
    Event,
    schemas.EventIn,
    schemas.EventRead,
    prepare=_prepare,
)


def create_event(session: Session, **values) -> dict:
    """Create an Event; keyword arguments are the fields of ``EventIn``,
    e.g. ``create_event(s, name="Break-in", start="1972-06-17",
    project_uuids=[case])``."""
    return base.create(session, EVENT, values)


def request_event(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, EVENT, uuid)


def request_events(
    session: Session,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    project_uuid: UUID | str | None = None,
) -> list[dict]:
    """List Event records; ``q`` filters by a substring of the name;
    ``project_uuid`` keeps only members of that Project."""
    return base.request_many(
        session, EVENT, q=q, limit=limit, offset=offset, project_uuid=project_uuid
    )


def update_event(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of an Event."""
    return base.update(session, EVENT, uuid, values)


def delete_event(session: Session, uuid: UUID | str) -> None:
    base.delete(session, EVENT, uuid)


#
# Timeline
#


def request_timeline(session: Session, element_uuid: UUID | str) -> list[dict]:
    """The events an element is linked to by a relationship (either way),
    oldest first; events with no date come last. Each is an Event record
    plus ``kinds``: the kinds of the relationships linking the two."""
    from hominy.relationship.models import Relationship

    element = base.get_element(session, Element, element_uuid)
    rels = session.scalars(
        select(Relationship).where(
            or_(Relationship.from_id == element.id, Relationship.to_id == element.id)
        )
    )
    kinds: dict[int, list[str]] = {}
    events: dict[int, Event] = {}
    for rel in rels:
        other = rel.to_element if rel.from_id == element.id else rel.from_element
        if isinstance(other, Event) and other.id != element.id:
            events[other.id] = other
            kinds.setdefault(other.id, [])
            if rel.kind not in kinds[other.id]:
                kinds[other.id].append(rel.kind)
    ordered = sorted(
        events.values(),
        key=lambda e: (sort_key(e.start), sort_key(e.end), e.name or "", e.id),
    )
    return [dict(EVENT.as_dict(e), kinds=sorted(kinds[e.id])) for e in ordered]

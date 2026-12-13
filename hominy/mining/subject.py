"""The element a document is mined for."""

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hominy.identifier.models import Identifier, normalize


@dataclass
class Subject:
    """What to look for: the subject's ``names`` (the first is its main
    name) and ``identifiers`` (``(kind, value)`` pairs, normalized). ``type``
    is the element type, used to check relationship kinds. ``uuid`` is None
    for a subject that isn't in the database."""

    names: list[str]
    type: str = "person"
    uuid: str | None = None
    identifiers: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.names = list(dict.fromkeys(n.strip() for n in self.names if n.strip()))
        if not self.names:
            raise ValueError("a subject needs at least one name")
        self.identifiers = list(
            dict.fromkeys(normalize(k, v) for k, v in self.identifiers)
        )

    @property
    def name(self) -> str:
        return self.names[0]

    def to_dict(self) -> dict:
        return {
            "uuid": self.uuid,
            "type": self.type,
            "names": self.names,
            "identifiers": [{"kind": k, "value": v} for k, v in self.identifiers],
        }


def load_subject(session: Session, uuid: UUID | str) -> Subject:
    """The subject for an element: a person's or organization's name, full
    name and aliases, and the identifiers it holds (linked to it, or of its
    accounts)."""
    from hominy.identifier.api import request_name_list
    from hominy.main.api import get_element
    from hominy.main.models import Element
    from hominy.relationship.models import Relationship
    from hominy.webpage.models import Account

    element = get_element(session, Element, uuid)
    if element.type in ("person", "organization"):
        names = request_name_list(session, element.uuid)
    else:
        names = [element.name or ""]

    identifiers = []
    if isinstance(element, Identifier):
        identifiers.append((element.kind, element.value))
    rels = session.scalars(
        select(Relationship).where(
            or_(Relationship.from_id == element.id, Relationship.to_id == element.id)
        )
    )
    for rel in rels:
        other = rel.to_element if rel.from_id == element.id else rel.from_element
        if isinstance(other, Identifier) and other.kind != "name":
            identifiers.append((other.kind, other.value))
    accounts = session.scalars(
        select(Account).where(
            or_(Account.person_id == element.id, Account.organization_id == element.id)
        )
    )
    for account in accounts:
        if account.identifier is not None:
            identifiers.append((account.identifier.kind, account.identifier.value))
        if account.url:
            identifiers.append(("url", account.url))

    return Subject(
        names=names,
        type=element.type,
        uuid=str(element.uuid),
        identifiers=identifiers,
    )

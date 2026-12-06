"""Relationship model: a typed, dated link between any two Elements."""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

#: Kinds with no direction: "A married_to B" says the same as "B married_to A".
#: Relationships of these kinds are undirected (no arrow in the graph).
UNDIRECTED_KINDS = frozenset(
    {
        "married_to",
        "partner_of",
        "sibling_of",
        "friend_of",
        "knows",
        "colleague_of",
        "interacts_with",
        "related_to",
    }
)


def is_undirected(kind: str | None) -> bool:
    """Whether relationships of this kind have no direction."""
    return kind in UNDIRECTED_KINDS


class Relationship(Element):
    """Link ``from_element --kind--> to_element``, e.g.
    person "lives_at" place, person "works_for" organization,
    person "parent_of" person, person "uses" identifier.

    Whether it has a direction depends only on its kind: the kinds in
    ``UNDIRECTED_KINDS`` (married_to, sibling_of...) are undirected, and
    which end is "from" doesn't matter for them.

    A Relationship is itself an Element, so it can carry notes, sources,
    data files and project membership like anything else.
    """

    __tablename__ = "relationship"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    from_id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), index=True
    )
    to_id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(64), index=True)
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]

    from_element: Mapped[Element] = relationship(
        primaryjoin=lambda: Relationship.from_id == Element.id,
        foreign_keys=lambda: [Relationship.from_id],
        remote_side=lambda: [Element.id],
        back_populates="outgoing",
    )
    to_element: Mapped[Element] = relationship(
        primaryjoin=lambda: Relationship.to_id == Element.id,
        foreign_keys=lambda: [Relationship.to_id],
        remote_side=lambda: [Element.id],
        back_populates="incoming",
    )

    @property
    def undirected(self) -> bool:
        return is_undirected(self.kind)

    __mapper_args__ = {
        "polymorphic_identity": "relationship",
        "inherit_condition": id == Element.id,
    }

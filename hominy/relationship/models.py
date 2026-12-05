"""Relationship model: a typed, dated link between any two Elements."""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element


class Relationship(Element):
    """Directed link ``from_element --kind--> to_element``, e.g.
    person "lives_at" place, person "works_for" organization,
    person "parent_of" person, person "uses" identifier.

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

    __mapper_args__ = {
        "polymorphic_identity": "relationship",
        "inherit_condition": id == Element.id,
    }

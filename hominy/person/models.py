"""Person models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, Element

if TYPE_CHECKING:
    from hominy.place.models import Place
    from hominy.webpage.models import Account


person_place = Table(
    "person_place",
    Base.metadata,
    Column("person_id", ForeignKey("person.id", ondelete="CASCADE"), primary_key=True),
    Column("place_id", ForeignKey("place.id", ondelete="CASCADE"), primary_key=True),
)


class Person(Element):
    """Human in the world."""

    __tablename__ = "person"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    fullname: Mapped[str | None]
    sex: Mapped[str | None]

    places: Mapped[list[Place]] = relationship(
        secondary=person_place, back_populates="people"
    )
    accounts: Mapped[list[Account]] = relationship(
        back_populates="person", foreign_keys="Account.person_id"
    )

    __mapper_args__ = {"polymorphic_identity": "person"}


class PersonLink(Base):
    """Labelled link from one Person to another (e.g. "parent", "coworker")."""

    __tablename__ = "person_link"

    from_person_id: Mapped[int] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    to_person_id: Mapped[int] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    label: Mapped[str | None]

    from_person: Mapped[Person] = relationship(foreign_keys=[from_person_id])
    to_person: Mapped[Person] = relationship(foreign_keys=[to_person_id])

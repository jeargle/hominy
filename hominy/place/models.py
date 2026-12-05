"""Place model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.organization.models import Organization
    from hominy.person.models import Person


class Place(Element):
    """Physical location."""

    __tablename__ = "place"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    country: Mapped[str | None]
    state: Mapped[str | None]
    county: Mapped[str | None]
    city: Mapped[str | None]
    street: Mapped[str | None]
    street_number: Mapped[str | None]
    unit: Mapped[str | None]
    postal_code: Mapped[str | None]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]

    people: Mapped[list[Person]] = relationship(
        secondary="person_place", back_populates="places"
    )
    organizations: Mapped[list[Organization]] = relationship(
        secondary="organization_place", back_populates="places"
    )

    __mapper_args__ = {"polymorphic_identity": "place"}

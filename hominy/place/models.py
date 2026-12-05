"""Place model."""

from __future__ import annotations

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from hominy.main.models import Element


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

    __mapper_args__ = {"polymorphic_identity": "place"}

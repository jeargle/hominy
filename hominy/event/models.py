"""Event model."""

from __future__ import annotations

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from hominy.main.models import Element


class Event(Element):
    """Something that happened: a meeting, an arrest, a wedding, a data breach.

    ``start`` and ``end`` are partial dates (``hominy.main.dates``): as much
    of the date and time as is known, e.g. ``"1972"`` or
    ``"1972-06-17T02:30"``. An event at one moment has only ``start``; one
    that lasted has both, when both are known. ``approximate`` marks dates
    that are uncertain ("around June 1972").

    People, organizations and places are linked to an event by
    relationships (``attended``, ``participated_in``, ``occurred_at``...).
    """

    __tablename__ = "event"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    start: Mapped[str | None] = mapped_column(String(32), index=True)
    end: Mapped[str | None] = mapped_column(String(32))
    approximate: Mapped[bool] = mapped_column(default=False)

    __mapper_args__ = {"polymorphic_identity": "event"}

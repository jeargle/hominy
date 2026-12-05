"""Organization model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, Element

if TYPE_CHECKING:
    from hominy.place.models import Place
    from hominy.webpage.models import Account, Webpage


organization_place = Table(
    "organization_place",
    Base.metadata,
    Column(
        "organization_id",
        ForeignKey("organization.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("place_id", ForeignKey("place.id", ondelete="CASCADE"), primary_key=True),
)


class Organization(Element):
    """Community of people: business, non-profit, club, forum, etc."""

    __tablename__ = "organization"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )
    user_webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )

    webpage: Mapped[Webpage | None] = relationship(foreign_keys=[webpage_id])
    user_webpage: Mapped[Webpage | None] = relationship(foreign_keys=[user_webpage_id])
    places: Mapped[list[Place]] = relationship(
        secondary=organization_place, back_populates="organizations"
    )
    accounts: Mapped[list[Account]] = relationship(
        back_populates="organization", foreign_keys="Account.organization_id"
    )

    __mapper_args__ = {
        "polymorphic_identity": "organization",
        "inherit_condition": id == Element.id,
    }

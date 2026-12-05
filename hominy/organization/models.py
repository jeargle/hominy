"""Organization model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.webpage.models import Account, Platform, Webpage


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
    platforms: Mapped[list[Platform]] = relationship(
        back_populates="organization", foreign_keys="Platform.organization_id"
    )
    accounts: Mapped[list[Account]] = relationship(
        back_populates="organization", foreign_keys="Account.organization_id"
    )

    __mapper_args__ = {
        "polymorphic_identity": "organization",
        "inherit_condition": id == Element.id,
    }

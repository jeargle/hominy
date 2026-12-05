"""Person models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.webpage.models import Account


class Person(Element):
    """Human in the world."""

    __tablename__ = "person"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    fullname: Mapped[str | None]
    sex: Mapped[str | None]

    accounts: Mapped[list[Account]] = relationship(
        back_populates="person", foreign_keys="Account.person_id"
    )

    __mapper_args__ = {"polymorphic_identity": "person"}

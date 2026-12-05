"""Webpage and Account models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.organization.models import Organization
    from hominy.person.models import Person


class Webpage(Element):
    """A website or online service."""

    __tablename__ = "webpage"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )

    accounts: Mapped[list[Account]] = relationship(
        back_populates="webpage", foreign_keys="Account.webpage_id"
    )

    __mapper_args__ = {"polymorphic_identity": "webpage"}


class Account(Element):
    """Identity on an online service, owned by a person or an organization."""

    __tablename__ = "account"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("person.id", ondelete="SET NULL")
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL")
    )
    webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )

    person: Mapped[Person | None] = relationship(
        back_populates="accounts", foreign_keys=[person_id]
    )
    organization: Mapped[Organization | None] = relationship(
        back_populates="accounts", foreign_keys=[organization_id]
    )
    webpage: Mapped[Webpage | None] = relationship(
        back_populates="accounts", foreign_keys=[webpage_id]
    )

    __mapper_args__ = {
        "polymorphic_identity": "account",
        "inherit_condition": id == Element.id,
    }

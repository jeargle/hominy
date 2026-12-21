"""Webpage, Platform and Account models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.identifier.models import Identifier
    from hominy.organization.models import Organization
    from hominy.person.models import Person
    from hominy.unknown.models import Unknown


class Webpage(Element):
    """A single web page or website."""

    __tablename__ = "webpage"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )

    __mapper_args__ = {"polymorphic_identity": "webpage"}


class Platform(Element):
    """Online service where accounts live: reddit, GitHub, an IRC network...

    ``profile_url`` is a template for account pages with ``{}`` where the
    username goes, e.g. ``https://www.reddit.com/user/{}``.
    """

    __tablename__ = "platform"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    profile_url: Mapped[str | None]
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL")
    )

    organization: Mapped[Organization | None] = relationship(
        back_populates="platforms", foreign_keys=[organization_id]
    )
    accounts: Mapped[list[Account]] = relationship(
        back_populates="platform", foreign_keys="Account.platform_id"
    )

    __mapper_args__ = {
        "polymorphic_identity": "platform",
        "inherit_condition": id == Element.id,
    }

    def profile_url_for(self, username: str) -> str | None:
        if self.profile_url and "{}" in self.profile_url:
            return self.profile_url.replace("{}", username)
        return None


class Account(Element):
    """An identifier (usually a username) on a Platform, owned by a person or
    an organization.

    When the owner or the platform isn't known, ``unknown_owner`` or
    ``unknown_platform`` can point at an Unknown placeholder instead (#88).
    An unknown owner doesn't go with a known one, nor an unknown platform
    with a known one."""

    __tablename__ = "account"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    platform_id: Mapped[int | None] = mapped_column(
        ForeignKey("platform.id", ondelete="SET NULL"), index=True
    )
    identifier_id: Mapped[int | None] = mapped_column(
        ForeignKey("identifier.id", ondelete="SET NULL"), index=True
    )
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("person.id", ondelete="SET NULL")
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL")
    )
    unknown_owner_id: Mapped[int | None] = mapped_column(
        ForeignKey("unknown.id", ondelete="SET NULL"), index=True
    )
    unknown_platform_id: Mapped[int | None] = mapped_column(
        ForeignKey("unknown.id", ondelete="SET NULL"), index=True
    )

    platform: Mapped[Platform | None] = relationship(
        back_populates="accounts", foreign_keys=[platform_id]
    )
    identifier: Mapped[Identifier | None] = relationship(
        back_populates="accounts", foreign_keys=[identifier_id]
    )
    person: Mapped[Person | None] = relationship(
        back_populates="accounts", foreign_keys=[person_id]
    )
    organization: Mapped[Organization | None] = relationship(
        back_populates="accounts", foreign_keys=[organization_id]
    )
    unknown_owner: Mapped[Unknown | None] = relationship(
        back_populates="owned_accounts", foreign_keys=[unknown_owner_id]
    )
    unknown_platform: Mapped[Unknown | None] = relationship(
        back_populates="hosted_accounts", foreign_keys=[unknown_platform_id]
    )

    __mapper_args__ = {
        "polymorphic_identity": "account",
        "inherit_condition": id == Element.id,
    }

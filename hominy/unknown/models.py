"""Unknown model: a placeholder for something known to exist but not yet
identified, or not even typed (#88)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.webpage.models import Account

#: The types an Unknown can become (see ``hominy.unknown.api.convert_unknown``).
#: These are the graph's entity types; identifiers, accounts and data files
#: hang off entities rather than standing for something unknown.
ENTITY_TYPES = ("person", "organization", "place", "event", "webpage", "platform")


class Unknown(Element):
    """Something that exists but isn't identified yet: the owner of an
    account, whoever registered a domain. A target for further searches.

    It's an element like any other (projects, notes, sources, relationships),
    usually without a name (shown as "?"). Once enough is known it's
    converted to its real type in place, keeping its ID and UUID, or merged
    into an element that turns out to be the same thing.

    ``owned_accounts`` and ``hosted_accounts`` are accounts whose owner or
    platform is this Unknown (``Account.unknown_owner`` and
    ``Account.unknown_platform``).
    """

    __tablename__ = "unknown"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )

    owned_accounts: Mapped[list[Account]] = relationship(
        back_populates="unknown_owner", foreign_keys="Account.unknown_owner_id"
    )
    hosted_accounts: Mapped[list[Account]] = relationship(
        back_populates="unknown_platform", foreign_keys="Account.unknown_platform_id"
    )

    __mapper_args__ = {"polymorphic_identity": "unknown"}

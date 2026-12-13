"""Identifier model: email address, phone number, username, domain, etc."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Element

if TYPE_CHECKING:
    from hominy.webpage.models import Account

#: Kinds with built-in normalization. Other kinds are allowed and only have
#: surrounding whitespace stripped.
KNOWN_KINDS = (
    "email",
    "phone",
    "username",
    "name",
    "domain",
    "ip",
    "url",
    "other",
)


def normalize(kind: str, value: str) -> tuple[str, str]:
    """Canonical ``(kind, value)``, so the same identifier always compares equal.

    Emails and domains are lowercased, phone numbers keep only digits (and a
    leading ``+``), usernames are kept as typed apart from whitespace and a
    leading ``@``. Names (aliases of a person or organization) keep their
    case, with runs of whitespace collapsed to one space.
    """
    kind = kind.strip().lower()
    value = value.strip()
    if kind in ("email", "domain"):
        value = value.lower().rstrip(".")
    elif kind == "phone":
        plus = value.startswith("+")
        value = ("+" if plus else "") + re.sub(r"\D", "", value)
    elif kind == "username":
        value = value.removeprefix("@")
    elif kind == "name":
        value = " ".join(value.split())
    return kind, value


class Identifier(Element):
    """A value that identifies someone or something online or offline.

    Link it to people and organizations with Relationships (e.g. person
    "uses" identifier); accounts point to their username Identifier directly.

    Several nodes can have the same ``(kind, value)``: people don't share an
    identifier node unless there's evidence they share it on purpose, so a
    match on the value alone is only a candidate for merging (see
    ``hominy.identifier.api.request_same_value``).
    """

    __tablename__ = "identifier"
    __table_args__ = (Index("ix_identifier_kind_value", "kind", "value"),)

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(32), index=True)
    value: Mapped[str] = mapped_column(String, index=True)

    accounts: Mapped[list[Account]] = relationship(
        back_populates="identifier", foreign_keys="Account.identifier_id"
    )

    __mapper_args__ = {
        "polymorphic_identity": "identifier",
        "inherit_condition": id == Element.id,
    }

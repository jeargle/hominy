"""Identifier API schemas."""

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs

# Identifier


class IdentifierIn(ElementIn):
    kind: str | None = Field(
        None, description="email, phone, username, domain, ip, url, other..."
    )
    value: str | None = None


class IdentifierRead(ElementRead):
    kind: str
    value: str
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")

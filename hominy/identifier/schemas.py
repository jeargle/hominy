"""Identifier API schemas."""

from pydantic import BaseModel, Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs

# Identifier


class IdentifierIn(ElementIn):
    kind: str | None = Field(
        None, description="email, phone, username, name, domain, ip, url, other..."
    )
    value: str | None = None


class IdentifierRead(ElementRead):
    kind: str
    value: str
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")


class AliasIn(BaseModel):
    name: str = Field(description="Another name the person or organization uses")

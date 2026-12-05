"""Webpage API schemas."""

from uuid import UUID

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUID

# Webpage


class WebpageIn(ElementIn):
    pass


class WebpageRead(ElementRead):
    pass


# Account


class AccountIn(ElementIn):
    person_uuid: UUID | None = None
    organization_uuid: UUID | None = None
    webpage_uuid: UUID | None = None


class AccountRead(ElementRead):
    person_uuid: RefUUID = Field(None, validation_alias="person")
    organization_uuid: RefUUID = Field(None, validation_alias="organization")
    webpage_uuid: RefUUID = Field(None, validation_alias="webpage")

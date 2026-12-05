"""Organization API schemas."""

from uuid import UUID

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUID, RefUUIDs

# Organization


class OrganizationIn(ElementIn):
    webpage_uuid: UUID | None = None
    user_webpage_uuid: UUID | None = None
    place_uuids: list[UUID] | None = None


class OrganizationRead(ElementRead):
    webpage_uuid: RefUUID = Field(None, validation_alias="webpage")
    user_webpage_uuid: RefUUID = Field(None, validation_alias="user_webpage")
    place_uuids: RefUUIDs = Field(default_factory=list, validation_alias="places")
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")

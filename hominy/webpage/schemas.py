"""Webpage, Platform and Account API schemas."""

from uuid import UUID

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUID, RefUUIDs

# Webpage


class WebpageIn(ElementIn):
    pass


class WebpageRead(ElementRead):
    pass


# Platform


class PlatformIn(ElementIn):
    profile_url: str | None = Field(
        None, description="Account page template, '{}' marks the username"
    )
    organization_uuid: UUID | None = None


class PlatformRead(ElementRead):
    profile_url: str | None
    organization_uuid: RefUUID = Field(None, validation_alias="organization")
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")


# Account


class AccountIn(ElementIn):
    platform_uuid: UUID | None = None
    identifier_uuid: UUID | None = None
    username: str | None = Field(
        None,
        description="Shortcut for identifier_uuid: finds or creates the "
        "username Identifier",
    )
    person_uuid: UUID | None = None
    organization_uuid: UUID | None = None
    unknown_owner_uuid: UUID | None = Field(
        None,
        description="An Unknown standing for an owner not yet identified "
        "(instead of person_uuid or organization_uuid)",
    )
    unknown_platform_uuid: UUID | None = Field(
        None,
        description="An Unknown standing for a platform not yet identified "
        "(instead of platform_uuid)",
    )


class AccountRead(ElementRead):
    platform_uuid: RefUUID = Field(None, validation_alias="platform")
    identifier_uuid: RefUUID = Field(None, validation_alias="identifier")
    person_uuid: RefUUID = Field(None, validation_alias="person")
    organization_uuid: RefUUID = Field(None, validation_alias="organization")
    unknown_owner_uuid: RefUUID = Field(None, validation_alias="unknown_owner")
    unknown_platform_uuid: RefUUID = Field(None, validation_alias="unknown_platform")

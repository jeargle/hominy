"""Person API schemas."""

from uuid import UUID

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs

# Person


class PersonIn(ElementIn):
    fullname: str | None = None
    sex: str | None = None
    place_uuids: list[UUID] | None = None


class PersonRead(ElementRead):
    fullname: str | None
    sex: str | None
    place_uuids: RefUUIDs = Field(default_factory=list, validation_alias="places")
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")

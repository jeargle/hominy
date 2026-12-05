"""Person API schemas."""

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs

# Person


class PersonIn(ElementIn):
    fullname: str | None = None
    sex: str | None = None


class PersonRead(ElementRead):
    fullname: str | None
    sex: str | None
    account_uuids: RefUUIDs = Field(default_factory=list, validation_alias="accounts")

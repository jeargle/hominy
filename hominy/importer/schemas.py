"""Import API schemas."""

from uuid import UUID

from pydantic import BaseModel


class ImportResult(BaseModel):
    tool: str
    accounts_found: int
    accounts_created: int
    platforms_created: int
    account_uuids: list[UUID]
    identifier_uuids: list[UUID]
    #: Unknown owners of the accounts (imports without a person, #88).
    unknown_uuids: list[UUID] = []

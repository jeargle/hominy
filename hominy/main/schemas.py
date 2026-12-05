"""Shared Pydantic schemas: element base classes, notes, UUID helpers.

``*In`` schemas are used for both create (POST) and partial update (PATCH):
every field is optional, and PATCH only touches the fields that were sent.
References to other elements are passed and returned as UUIDs.
"""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _uuid_of(value: Any) -> Any:
    return getattr(value, "uuid", value)


def _uuids_of(values: Any) -> Any:
    return [_uuid_of(v) for v in values or []]


RefUUID = Annotated[UUID | None, BeforeValidator(_uuid_of)]
RefUUIDs = Annotated[list[UUID], BeforeValidator(_uuids_of)]


class ElementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    url: str | None = None
    description: str | None = None


class ElementRead(BaseModel):
    # from_attributes: build from ORM objects; populate_by_name: also accept
    # the dicts returned by the CRUD functions (keys are field names).
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    uuid: UUID
    type: str
    name: str | None
    url: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime


# Note


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    element_uuid: RefUUID = Field(validation_alias="element")
    text: str
    created_at: datetime

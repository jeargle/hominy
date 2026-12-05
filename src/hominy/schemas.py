"""Pydantic request/response schemas.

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
    model_config = ConfigDict(from_attributes=True)

    uuid: UUID
    type: str
    name: str | None
    url: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime


# Place


class PlaceIn(ElementIn):
    country: str | None = None
    state: str | None = None
    county: str | None = None
    city: str | None = None
    street: str | None = None
    street_number: str | None = None
    unit: str | None = None
    postal_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class PlaceRead(ElementRead):
    country: str | None
    state: str | None
    county: str | None
    city: str | None
    street: str | None
    street_number: str | None
    unit: str | None
    postal_code: str | None
    latitude: float | None
    longitude: float | None


# Webpage


class WebpageIn(ElementIn):
    pass


class WebpageRead(ElementRead):
    pass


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


# Account


class AccountIn(ElementIn):
    person_uuid: UUID | None = None
    organization_uuid: UUID | None = None
    webpage_uuid: UUID | None = None


class AccountRead(ElementRead):
    person_uuid: RefUUID = Field(None, validation_alias="person")
    organization_uuid: RefUUID = Field(None, validation_alias="organization")
    webpage_uuid: RefUUID = Field(None, validation_alias="webpage")


# DataFile


class DataFileIn(ElementIn):
    path: str | None = None


class DataFileRead(ElementRead):
    path: str | None
    element_uuids: RefUUIDs = Field(default_factory=list, validation_alias="elements")


# Note


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    element_uuid: RefUUID = Field(validation_alias="element")
    text: str
    created_at: datetime

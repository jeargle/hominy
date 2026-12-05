"""Datafile API schemas."""

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs

# DataFile


class DataFileIn(ElementIn):
    path: str | None = None


class DataFileRead(ElementRead):
    path: str | None
    element_uuids: RefUUIDs = Field(default_factory=list, validation_alias="elements")

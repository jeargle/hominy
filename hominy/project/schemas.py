"""Project API schemas."""

from uuid import UUID

from pydantic import Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs


class ProjectIn(ElementIn):
    element_uuids: list[UUID] | None = Field(
        None, description="Replaces the whole membership list"
    )


class ProjectRead(ElementRead):
    element_uuids: RefUUIDs = Field(default_factory=list, validation_alias="elements")

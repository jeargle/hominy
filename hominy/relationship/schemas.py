"""Relationship API schemas."""

from datetime import date
from uuid import UUID

from pydantic import Field, model_validator

from hominy.main.schemas import ElementIn, ElementRead, RefUUID


class RelationshipIn(ElementIn):
    from_uuid: UUID | None = None
    to_uuid: UUID | None = None
    kind: str | None = Field(
        None, description="e.g. lives_at, works_for, parent_of, uses, knows"
    )
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def _dates_in_order(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self


class RelationshipRead(ElementRead):
    from_uuid: RefUUID = Field(validation_alias="from_element")
    to_uuid: RefUUID = Field(validation_alias="to_element")
    kind: str
    undirected: bool = Field(
        False, description="The kind has no direction (e.g. married_to)"
    )
    start_date: date | None
    end_date: date | None

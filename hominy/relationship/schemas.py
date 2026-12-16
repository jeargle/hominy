"""Relationship API schemas."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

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


class RelationshipKindIn(BaseModel):
    name: str | None = Field(None, description="e.g. mentors (create only)")
    from_types: list[str] | None = Field(
        None, description="Element types allowed at the from end, e.g. [person]"
    )
    to_types: list[str] | None = Field(
        None, description="Types allowed at the to end (default: from_types)"
    )
    undirected: bool | None = Field(
        None, description="No direction: both ends take the same types"
    )
    description: str | None = None


class RelationshipKindRead(BaseModel):
    name: str
    from_types: list[str]
    to_types: list[str]
    undirected: bool
    builtin: bool = Field(description="Built in (can't change) or custom")
    description: str | None
    count: int = Field(description="Relationships of this kind")
    classes: list[str] = Field(
        default_factory=list, description="Relationship classes it's in"
    )


class RelationshipClassIn(BaseModel):
    name: str | None = Field(None, description="e.g. education (create only)")
    kinds: list[str] | None = Field(
        None, description="The kinds in the class, e.g. [studied_at]"
    )
    description: str | None = None


class RelationshipClassRead(BaseModel):
    name: str
    kinds: list[str]
    builtin: bool = Field(description="Built in (can't be deleted) or added")
    description: str | None
    count: int = Field(description="Relationships of any of its kinds")

"""Shared Pydantic schemas: element base classes, notes, UUID helpers.

``*In`` schemas are used for both create (POST) and partial update (PATCH):
every field is optional, and PATCH only touches the fields that were sent.
References to other elements are passed and returned as UUIDs.
"""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field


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
    project_uuids: list[UUID] | None = Field(
        None,
        description="Projects this element belongs to (at least one when "
        "creating). Not used for projects and relationships.",
    )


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
    project_uuids: RefUUIDs = Field(default_factory=list, validation_alias="projects")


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


# Source (provenance)


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = None
    retrieved_at: AwareDatetime | None = None
    confidence: float | None = Field(None, ge=0, le=1)
    datafile_uuid: UUID | None = None
    description: str | None = None
    quote: str | None = Field(None, description="The exact supporting text")
    method: str | None = Field(
        None,
        max_length=64,
        description="How the fact was obtained: manual, import:maigret, "
        "mining:regex-email...",
    )


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    element_uuid: RefUUID = Field(validation_alias="element")
    url: str | None
    retrieved_at: datetime | None
    confidence: float | None
    datafile_uuid: RefUUID = Field(None, validation_alias="datafile")
    description: str | None
    quote: str | None = None
    method: str | None = None
    created_at: datetime


# Graph (neighbourhood of an element)


class GraphNode(BaseModel):
    uuid: UUID
    type: str
    name: str | None
    depth: int


class GraphEdge(BaseModel):
    source: UUID
    target: UUID
    kind: str = Field(description="Relationship kind, 'account', or a direct link")
    label: str = Field("", description="What to show on the edge")
    uuid: UUID | None = Field(
        None, description="The Relationship or Account the edge stands for"
    )
    element_type: str | None = Field(
        None, description="'relationship' or 'account', with uuid"
    )
    undirected: bool = Field(False, description="The edge has no direction")


class GraphRead(BaseModel):
    center: UUID
    project: UUID | None = Field(None, description="The project the graph is in")
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool


# Metadata: what the graph doesn't draw (#90)


class ElementRef(BaseModel):
    uuid: UUID
    type: str
    name: str | None


class MetadataIdentifier(BaseModel):
    uuid: UUID
    kind: str
    value: str
    relationship_uuid: UUID
    relationship_kind: str
    same_value: int = Field(
        description="Other identifiers with this kind and value in the project(s)"
    )


class MetadataAccount(BaseModel):
    uuid: UUID
    name: str | None
    username: str | None
    platform: ElementRef | None = Field(description="A platform or an unknown one")
    via: str = Field(description="'owner', or the kind of the relationship to it")
    relationship_uuid: UUID | None


class MetadataDataFile(BaseModel):
    uuid: UUID
    name: str | None
    path: str | None


class MetadataRead(BaseModel):
    identifiers: list[MetadataIdentifier]
    accounts: list[MetadataAccount]
    datafiles: list[MetadataDataFile]

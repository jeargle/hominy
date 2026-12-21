"""Project API schemas."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from hominy.main.schemas import ElementIn, ElementRead, RefUUIDs


class ProjectIn(ElementIn):
    element_uuids: list[UUID] | None = Field(
        None, description="Replaces the whole membership list"
    )


class ProjectRead(ElementRead):
    element_uuids: RefUUIDs = Field(default_factory=list, validation_alias="elements")


#
# Saved graph views (#55)
#

Coordinate = Annotated[float, Field(allow_inf_nan=False)]


class GraphViewNode(BaseModel):
    """A node as it was shown: its position (the center is at 0, 0) and
    whether it was pinned there."""

    model_config = ConfigDict(extra="forbid")
    uuid: UUID
    x: Coordinate
    y: Coordinate
    fixed: bool = False


class GraphViewEdge(BaseModel):
    """A link as it was shown; ``uuid`` is the relationship's or account's
    it stands for, if any."""

    model_config = ConfigDict(extra="forbid")
    source: UUID
    target: UUID
    kind: str = Field(max_length=64)
    uuid: UUID | None = None


class GraphViewSettings(BaseModel):
    """The graph page's controls: the node types hidden by the type filter,
    the relationship classes and kinds whose edges are hidden (``other`` is
    the kinds in no class, ``account`` the account edges), the layout
    (``force`` or ``fixed``), the spacing and whether links are labelled.
    A future view type (#60) can supply one of these."""

    model_config = ConfigDict(extra="forbid")
    hidden_types: list[str] = Field(default_factory=list)
    hidden_classes: list[str] = Field(default_factory=list)
    hidden_kinds: list[str] = Field(default_factory=list)
    layout: Literal["force", "fixed"] = "force"
    spacing: float = Field(1.0, ge=0.4, le=3)
    edge_labels: bool = True


class GraphViewIn(BaseModel):
    """Every field is optional when updating; a new view needs a name."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, max_length=128)
    center_uuid: UUID | None = Field(
        None,
        description="The element the graph is centered on; none (or the "
        "project) for the whole project's graph",
    )
    depth: int | None = Field(None, ge=1, le=4)
    settings: GraphViewSettings | None = None
    nodes: list[GraphViewNode] | None = Field(None, max_length=5000)
    edges: list[GraphViewEdge] | None = Field(None, max_length=20000)


class GraphViewSummary(BaseModel):
    uuid: UUID
    project_uuid: UUID
    name: str
    center_uuid: UUID = Field(
        description="The element the graph is centered on, or the project"
    )
    center_name: str | None
    depth: int
    node_count: int
    created_at: datetime
    updated_at: datetime


class GraphViewRead(GraphViewSummary):
    settings: GraphViewSettings
    nodes: list[GraphViewNode]
    edges: list[GraphViewEdge]

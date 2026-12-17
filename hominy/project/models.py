"""Project model: a named group of related Elements (an investigation)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, ForeignKey, String, Table, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, Element, UTCDateTime, utcnow

project_element = Table(
    "project_element",
    Base.metadata,
    Column(
        "project_id", ForeignKey("project.id", ondelete="CASCADE"), primary_key=True
    ),
    Column(
        "element_id",
        ForeignKey("element.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
)


class Project(Element):
    """Set of Elements that belong together. Membership is many-to-many, so an
    Element can be in any number of Projects."""

    __tablename__ = "project"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )

    elements: Mapped[list[Element]] = relationship(
        secondary=project_element,
        primaryjoin=lambda: Project.id == project_element.c.project_id,
        secondaryjoin=lambda: Element.id == project_element.c.element_id,
        back_populates="projects",
        order_by=lambda: Element.id,
    )
    graph_views: Mapped[list[GraphView]] = relationship(
        back_populates="project",
        foreign_keys=lambda: GraphView.project_id,
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by=lambda: GraphView.name,
    )

    __mapper_args__ = {
        "polymorphic_identity": "project",
        "inherit_condition": id == Element.id,
    }


class GraphView(Base):
    """A saved view of a project's graph (#55): what it's centered on, how
    deep it goes, its filters and layout settings, and where its nodes were.

    A view is re-applied, not replayed: the graph is fetched again, so nodes
    and links added since it was saved are shown too (laid out by the force
    simulation, since they have no saved position). ``nodes`` holds
    ``{"uuid", "x", "y", "fixed"}`` for each node shown when it was saved,
    with the center at (0, 0); ``edges`` holds the links shown, as
    ``{"source", "target", "kind", "uuid"}``. ``center_id`` is null for the
    whole project's graph, or once the element it was centered on is gone.
    Names are unique within a project."""

    __tablename__ = "graph_view"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid4)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    center_id: Mapped[int | None] = mapped_column(
        ForeignKey("element.id", ondelete="SET NULL")
    )
    depth: Mapped[int] = mapped_column(default=1)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    nodes: Mapped[list] = mapped_column(JSON, default=list)
    edges: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    project: Mapped[Project] = relationship(
        back_populates="graph_views", foreign_keys=[project_id]
    )
    center: Mapped[Element | None] = relationship(foreign_keys=[center_id])

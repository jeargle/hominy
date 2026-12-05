"""Project model: a named group of related Elements (an investigation)."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, Element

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

    __mapper_args__ = {
        "polymorphic_identity": "project",
        "inherit_condition": id == Element.id,
    }

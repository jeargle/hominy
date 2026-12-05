"""DataFile model."""

from __future__ import annotations

from sqlalchemy import Column, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, Element

datafile_element = Table(
    "datafile_element",
    Base.metadata,
    Column(
        "datafile_id", ForeignKey("datafile.id", ondelete="CASCADE"), primary_key=True
    ),
    Column(
        "element_id", ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    ),
)


class DataFile(Element):
    """File on disk (screenshot, export, document) linked to any Elements."""

    __tablename__ = "datafile"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    path: Mapped[str | None]

    elements: Mapped[list[Element]] = relationship(
        secondary=datafile_element,
        primaryjoin=lambda: DataFile.id == datafile_element.c.datafile_id,
        secondaryjoin=lambda: Element.id == datafile_element.c.element_id,
        back_populates="datafiles",
    )

    __mapper_args__ = {
        "polymorphic_identity": "datafile",
        "inherit_condition": id == Element.id,
    }

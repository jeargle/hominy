"""Base model classes.

Every tracked thing is an ``Element`` (joined-table inheritance), so notes and
data files can attach to any of them.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

if TYPE_CHECKING:
    from hominy.datafile.models import DataFile


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetime, also on SQLite (which drops the timezone)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if value.tzinfo is None:
                raise ValueError("naive datetime; use timezone-aware UTC")
            value = value.astimezone(UTC)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


class Base(DeclarativeBase):
    pass


class Element(Base):
    """Base class for everything stored in hominy."""

    __tablename__ = "element"

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, unique=True, index=True, default=uuid4)
    type: Mapped[str] = mapped_column(String(32))
    name: Mapped[str | None] = mapped_column(String, index=True)
    url: Mapped[str | None]
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    notes: Mapped[list["Note"]] = relationship(
        back_populates="element",
        cascade="all, delete-orphan",
        order_by="Note.id",
    )
    datafiles: Mapped[list["DataFile"]] = relationship(
        secondary="datafile_element",
        primaryjoin="Element.id == datafile_element.c.element_id",
        secondaryjoin="DataFile.id == datafile_element.c.datafile_id",
        back_populates="elements",
    )

    __mapper_args__ = {
        "polymorphic_on": "type",
        "polymorphic_identity": "element",
    }

    def add_note(self, text: str) -> "Note":
        note = Note(text=text)
        self.notes.append(note)
        return note

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.uuid} name={self.name!r}>"


class Note(Base):
    """Free-text note attached to any Element."""

    __tablename__ = "note"

    id: Mapped[int] = mapped_column(primary_key=True)
    element_id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    element: Mapped[Element] = relationship(back_populates="notes")

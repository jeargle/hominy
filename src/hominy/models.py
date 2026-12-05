"""SQLAlchemy models.

Every tracked thing is an ``Element`` (joined-table inheritance), so notes and
data files can attach to any of them.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, ForeignKey, String, Table, Text, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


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


person_place = Table(
    "person_place",
    Base.metadata,
    Column("person_id", ForeignKey("person.id", ondelete="CASCADE"), primary_key=True),
    Column("place_id", ForeignKey("place.id", ondelete="CASCADE"), primary_key=True),
)

organization_place = Table(
    "organization_place",
    Base.metadata,
    Column(
        "organization_id",
        ForeignKey("organization.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("place_id", ForeignKey("place.id", ondelete="CASCADE"), primary_key=True),
)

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


class Place(Element):
    """Physical location."""

    __tablename__ = "place"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    country: Mapped[str | None]
    state: Mapped[str | None]
    county: Mapped[str | None]
    city: Mapped[str | None]
    street: Mapped[str | None]
    street_number: Mapped[str | None]
    unit: Mapped[str | None]
    postal_code: Mapped[str | None]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]

    people: Mapped[list["Person"]] = relationship(
        secondary=person_place, back_populates="places"
    )
    organizations: Mapped[list["Organization"]] = relationship(
        secondary=organization_place, back_populates="places"
    )

    __mapper_args__ = {"polymorphic_identity": "place"}


class Webpage(Element):
    """A website or online service."""

    __tablename__ = "webpage"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )

    accounts: Mapped[list["Account"]] = relationship(
        back_populates="webpage", foreign_keys="Account.webpage_id"
    )

    __mapper_args__ = {"polymorphic_identity": "webpage"}


class Organization(Element):
    """Community of people: business, non-profit, club, forum, etc."""

    __tablename__ = "organization"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )
    user_webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )

    webpage: Mapped[Webpage | None] = relationship(foreign_keys=[webpage_id])
    user_webpage: Mapped[Webpage | None] = relationship(foreign_keys=[user_webpage_id])
    places: Mapped[list[Place]] = relationship(
        secondary=organization_place, back_populates="organizations"
    )
    accounts: Mapped[list["Account"]] = relationship(
        back_populates="organization", foreign_keys="Account.organization_id"
    )

    __mapper_args__ = {
        "polymorphic_identity": "organization",
        "inherit_condition": id == Element.id,
    }


class Person(Element):
    """Human in the world."""

    __tablename__ = "person"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    fullname: Mapped[str | None]
    sex: Mapped[str | None]

    places: Mapped[list[Place]] = relationship(
        secondary=person_place, back_populates="people"
    )
    accounts: Mapped[list["Account"]] = relationship(
        back_populates="person", foreign_keys="Account.person_id"
    )

    __mapper_args__ = {"polymorphic_identity": "person"}


class PersonLink(Base):
    """Labelled link from one Person to another (e.g. "parent", "coworker")."""

    __tablename__ = "person_link"

    from_person_id: Mapped[int] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    to_person_id: Mapped[int] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    label: Mapped[str | None]

    from_person: Mapped[Person] = relationship(foreign_keys=[from_person_id])
    to_person: Mapped[Person] = relationship(foreign_keys=[to_person_id])


class Account(Element):
    """Identity on an online service, owned by a person or an organization."""

    __tablename__ = "account"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[int | None] = mapped_column(
        ForeignKey("person.id", ondelete="SET NULL")
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organization.id", ondelete="SET NULL")
    )
    webpage_id: Mapped[int | None] = mapped_column(
        ForeignKey("webpage.id", ondelete="SET NULL")
    )

    person: Mapped[Person | None] = relationship(
        back_populates="accounts", foreign_keys=[person_id]
    )
    organization: Mapped[Organization | None] = relationship(
        back_populates="accounts", foreign_keys=[organization_id]
    )
    webpage: Mapped[Webpage | None] = relationship(
        back_populates="accounts", foreign_keys=[webpage_id]
    )

    __mapper_args__ = {
        "polymorphic_identity": "account",
        "inherit_condition": id == Element.id,
    }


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

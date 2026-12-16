"""Relationship model: a typed, dated link between any two Elements."""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String, Text, event, insert, select
from sqlalchemy.orm import Mapped, Session, mapped_column, object_session, relationship

from hominy.main.models import Base, Element
from hominy.relationship.kinds import (
    BUILTIN_CLASSES,
    KINDS,
    UNDIRECTED_KINDS,
    is_undirected,
)

__all__ = [
    "UNDIRECTED_KINDS",
    "Relationship",
    "RelationshipClass",
    "RelationshipClassKind",
    "RelationshipKind",
    "is_undirected",
    "undirected_kinds",
]


class RelationshipKind(Base):
    """A custom relationship kind: which element types it links, like the
    built-in ones in ``hominy.relationship.kinds.KINDS``. ``from_types`` and
    ``to_types`` are comma-separated element types."""

    __tablename__ = "relationship_kind"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    from_types: Mapped[str] = mapped_column(String)
    to_types: Mapped[str] = mapped_column(String)
    undirected: Mapped[bool] = mapped_column(default=False)
    description: Mapped[str | None] = mapped_column(Text)


class RelationshipClass(Base):
    """A named set of relationship kinds, e.g. "family" (parent_of,
    married_to...) or "employment" (works_for, manages...). Classes are
    defined independently: they can overlap, and they needn't cover every
    kind. ``builtin`` classes (``BUILTIN_CLASSES``) can't be deleted."""

    __tablename__ = "relationship_class"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    builtin: Mapped[bool] = mapped_column(default=False)
    description: Mapped[str | None] = mapped_column(Text)

    members: Mapped[list[RelationshipClassKind]] = relationship(
        cascade="all, delete-orphan",
        order_by=lambda: RelationshipClassKind.kind,
        back_populates="rel_class",
    )

    @property
    def kinds(self) -> list[str]:
        return sorted(m.kind for m in self.members)


class RelationshipClassKind(Base):
    """One kind in a RelationshipClass. Kinds are named (built-in kinds have
    no rows), so this holds the kind's name."""

    __tablename__ = "relationship_class_kind"

    class_id: Mapped[int] = mapped_column(
        ForeignKey("relationship_class.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)

    rel_class: Mapped[RelationshipClass] = relationship(back_populates="members")


@event.listens_for(RelationshipClassKind.__table__, "after_create")
def _add_builtin_classes(target, connection, **kw) -> None:
    """A new database (``create_all``) starts with the built-in classes; the
    migration that adds the tables adds them too."""
    classes = RelationshipClass.__table__
    for name, (description, kinds) in BUILTIN_CLASSES.items():
        class_id = connection.execute(
            insert(classes).values(name=name, builtin=True, description=description)
        ).inserted_primary_key[0]
        connection.execute(
            insert(target), [{"class_id": class_id, "kind": k} for k in kinds]
        )


def undirected_kinds(session: Session) -> frozenset[str]:
    """Every kind with no direction: built-in and custom."""
    custom = session.scalars(
        select(RelationshipKind.name).where(RelationshipKind.undirected)
    )
    return UNDIRECTED_KINDS | frozenset(custom)


class Relationship(Element):
    """Link ``from_element --kind--> to_element``, e.g.
    person "lives_at" place, person "works_for" organization,
    person "parent_of" person, person "uses" identifier.

    Whether it has a direction depends only on its kind: the kinds in
    ``UNDIRECTED_KINDS`` (married_to, sibling_of...) and custom kinds marked
    undirected have no direction, and which end is "from" doesn't matter for
    them. Which types each kind can link is in ``hominy.relationship.kinds``
    (built-in) and ``RelationshipKind`` (custom).

    A Relationship is itself an Element, so it can carry notes, sources,
    data files and project membership like anything else.
    """

    __tablename__ = "relationship"

    id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), primary_key=True
    )
    from_id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), index=True
    )
    to_id: Mapped[int] = mapped_column(
        ForeignKey("element.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(64), index=True)
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]

    from_element: Mapped[Element] = relationship(
        primaryjoin=lambda: Relationship.from_id == Element.id,
        foreign_keys=lambda: [Relationship.from_id],
        remote_side=lambda: [Element.id],
        back_populates="outgoing",
    )
    to_element: Mapped[Element] = relationship(
        primaryjoin=lambda: Relationship.to_id == Element.id,
        foreign_keys=lambda: [Relationship.to_id],
        remote_side=lambda: [Element.id],
        back_populates="incoming",
    )

    @property
    def undirected(self) -> bool:
        if self.kind in KINDS:
            return KINDS[self.kind].undirected
        session = object_session(self)
        if session is None:
            return False
        return bool(
            session.scalar(
                select(RelationshipKind.undirected).where(
                    RelationshipKind.name == self.kind
                )
            )
        )

    __mapper_args__ = {
        "polymorphic_identity": "relationship",
        "inherit_condition": id == Element.id,
    }

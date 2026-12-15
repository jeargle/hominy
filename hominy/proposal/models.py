"""Graph update proposals: changes found by mining (or by looking for
duplicates) that a person accepts or rejects before they're committed.

Not elements: like user accounts, they're about the investigation's data,
not part of it, and never show up in projects or the graph.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import JSON, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from hominy.main.models import Base, UTCDateTime, utcnow

if TYPE_CHECKING:
    from hominy.project.models import Project


class Proposal(Base):
    """One run that proposes changes to one project's graph.

    ``mode`` says how it was made: ``build-out`` (new elements and
    relationships around the subjects, and evidence for existing ones),
    ``evidence`` (only evidence for what's already there) or ``fusion``
    (elements that may be the same). ``input`` holds what it was asked
    (subjects, kinds, depth...), ``documents`` the metadata of each mined
    document, and ``findings`` every finding the items point to, each with
    the index of its document. ``status`` is ``open`` while items are left
    to review, then ``closed``.
    """

    __tablename__ = "proposal"

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[UUID] = mapped_column(Uuid, unique=True, index=True, default=uuid4)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(16))
    title: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String(16), default="open")
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    documents: Mapped[list] = mapped_column(JSON, default=list)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    committed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    project: Mapped[Project] = relationship()
    items: Mapped[list[ProposalItem]] = relationship(
        back_populates="proposal",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ProposalItem.position",
    )


class ProposalItem(Base):
    """One proposed change: its ``operation`` (``add_element``,
    ``add_relationship``, ``add_source``, ``update_field`` or ``merge``) and
    what it does (``payload``), how sure the proposal is (``confidence``),
    the findings that back it (``finding_ids``, indexes into the proposal's
    findings), and its ``status``: ``pending``, ``accepted``, ``rejected``,
    or ``applied`` once committed (``result`` then says what it made).
    ``error`` is why it couldn't be applied, if a commit failed on it.

    In a payload, an element is ``{"uuid", "name", "type"}``, or
    ``{"item", "name", "type"}`` for one an ``add_element`` item of the same
    proposal makes (``item`` is its position).
    """

    __tablename__ = "proposal_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(
        ForeignKey("proposal.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    operation: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float | None]
    finding_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)

    proposal: Mapped[Proposal] = relationship(back_populates="items")

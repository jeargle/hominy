"""events (#59)

Revision ID: 5e7a1c9d2b40
Revises: 94b83849c281
Create Date: 2026-12-13 00:30:00.000000

Schema: an ``event`` table for Event elements, with ``start`` and ``end``
as partial dates (ISO 8601 prefixes such as "1972" or "1972-06-17T02:30")
and an ``approximate`` flag.

This release also adds built-in relationship kinds for events (attended,
participated_in, organized, witnessed, occurred_at, sub_event_of, led_to).
A custom kind with one of those names is hidden by the built-in one from now
on: each is logged as a warning, so its relationships can be checked.

Downgrade drops the table, deleting every event and the relationships,
notes and sources attached to them.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5e7a1c9d2b40"
down_revision: str | Sequence[str] | None = "94b83849c281"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

log = logging.getLogger("alembic.runtime.migration")

#: The built-in kinds this migration's release adds.
NEW_KINDS = (
    "attended",
    "participated_in",
    "organized",
    "witnessed",
    "occurred_at",
    "sub_event_of",
    "led_to",
)


def upgrade() -> None:
    op.create_table(
        "event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("start", sa.String(length=32), nullable=True),
        sa.Column("end", sa.String(length=32), nullable=True),
        sa.Column("approximate", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_event_start"), ["start"], unique=False)

    bind = op.get_bind()
    kinds = sa.table("relationship_kind", sa.column("name", sa.String))
    shadowed = bind.execute(
        sa.select(kinds.c.name).where(kinds.c.name.in_(NEW_KINDS))
    ).scalars()
    for name in shadowed:
        log.warning(
            "custom relationship kind %r is now built in (with the types it "
            "links fixed); check its relationships",
            name,
        )


def downgrade() -> None:
    bind = op.get_bind()
    element = sa.table("element", sa.column("id", sa.Integer), sa.column("type"))
    relationship = sa.table(
        "relationship", sa.column("id"), sa.column("from_id"), sa.column("to_id")
    )
    events = [
        r[0]
        for r in bind.execute(sa.select(element.c.id).where(element.c.type == "event"))
    ]
    rels = [
        r[0]
        for r in bind.execute(
            sa.select(relationship.c.id).where(
                relationship.c.from_id.in_(events) | relationship.c.to_id.in_(events)
            )
        )
    ]
    # SQLite may not enforce ON DELETE CASCADE, so delete what hangs off the
    # events and their relationships by hand.
    gone = events + rels
    bind.execute(sa.delete(relationship).where(relationship.c.id.in_(rels)))
    for name in ("note", "source", "project_element", "datafile_element"):
        table = sa.table(name, sa.column("element_id"))
        bind.execute(sa.delete(table).where(table.c.element_id.in_(gone)))
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_event_start"))
    op.drop_table("event")
    bind.execute(sa.delete(element).where(element.c.id.in_(gone)))

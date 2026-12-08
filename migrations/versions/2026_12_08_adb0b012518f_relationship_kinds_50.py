"""relationship kinds (#50)

Revision ID: adb0b012518f
Revises: 8bf2de94e432
Create Date: 2026-12-08 04:14:36.478371

Schema: a ``relationship_kind`` table for custom relationship kinds, each
with the element types allowed at its two ends (built-in kinds are in
``hominy.relationship.kinds``).

Data: every relationship's kind must now be a known kind. Each kind in use
that isn't built in becomes a custom kind allowing exactly the types it
links today (directed). Relationships of built-in kinds whose ends don't fit
that kind aren't changed: each kind is logged as a warning with a count, so
they can be fixed by hand (editing their dates or notes still works).

Downgrade drops the table.
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "adb0b012518f"
down_revision: str | Sequence[str] | None = "8bf2de94e432"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

log = logging.getLogger("alembic.runtime.migration")

#: The built-in kinds when this migration was written.
BUILTIN = frozenset(
    [
        "arrested_at",
        "board_member_of",
        "born_in",
        "buried_at",
        "colleague_of",
        "convicted_by",
        "directed",
        "discovered",
        "fired",
        "founded",
        "friend_of",
        "head_of",
        "interacts_with",
        "invested_in",
        "investigated",
        "knows",
        "links_to",
        "lived_in",
        "lives_at",
        "located_at",
        "located_in",
        "manages",
        "married_to",
        "member_of",
        "mentioned_in",
        "monarch_of",
        "owns",
        "pardoned_by",
        "parent_of",
        "part_of",
        "partner_of",
        "recruited",
        "related_to",
        "ruled_against",
        "sibling_of",
        "source_for",
        "studied_at",
        "targeted",
        "testified_to",
        "uses",
        "visited",
        "works_for",
        "worships_at",
    ]
)


def upgrade() -> None:
    kinds = op.create_table(
        "relationship_kind",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("from_types", sa.String(), nullable=False),
        sa.Column("to_types", sa.String(), nullable=False),
        sa.Column("undirected", sa.Boolean(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    rows = op.get_bind().execute(
        sa.text(
            "SELECT r.kind, f.type, t.type FROM relationship r"
            " JOIN element f ON f.id = r.from_id"
            " JOIN element t ON t.id = r.to_id"
        )
    )
    seen: dict[str, tuple[set, set]] = {}
    for kind, from_type, to_type in rows:
        ends = seen.setdefault(kind, (set(), set()))
        ends[0].add(from_type)
        ends[1].add(to_type)
    custom = {k: v for k, v in seen.items() if k not in BUILTIN}
    if custom:
        op.bulk_insert(
            kinds,
            [
                {
                    "name": name,
                    "from_types": ",".join(sorted(from_types)),
                    "to_types": ",".join(sorted(to_types)),
                    "undirected": False,
                    "description": "Added from existing relationships.",
                }
                for name, (from_types, to_types) in sorted(custom.items())
            ],
        )
        log.info("added %d custom relationship kinds in use", len(custom))
    _warn_misfits()


def _warn_misfits() -> None:
    """Log built-in kinds used between types they don't allow."""
    try:
        from hominy.relationship.kinds import KINDS
    except ImportError:  # pragma: no cover
        return
    rows = op.get_bind().execute(
        sa.text(
            "SELECT r.kind, f.type, t.type FROM relationship r"
            " JOIN element f ON f.id = r.from_id"
            " JOIN element t ON t.id = r.to_id"
        )
    )
    misfits: dict[str, int] = {}
    for kind, from_type, to_type in rows:
        rule = KINDS.get(kind)
        if rule is not None and not rule.allows(from_type, to_type):
            misfits[kind] = misfits.get(kind, 0) + 1
    for kind, count in sorted(misfits.items()):
        log.warning(
            "%d %s relationship(s) link types that kind doesn't allow", count, kind
        )


def downgrade() -> None:
    op.drop_table("relationship_kind")

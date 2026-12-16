"""relationship classes (#78)

Revision ID: 3b8e2f6a9c14
Revises: 998443b68283
Create Date: 2026-12-16 00:20:00.000000

Schema: ``relationship_class`` (a named set of relationship kinds, like
family or employment) and ``relationship_class_kind`` (the kinds in each
class, by name, since built-in kinds have no rows).

Data: adds the built-in classes "family" and "employment", as they were when
this migration was written.

Downgrade drops both tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3b8e2f6a9c14"
down_revision: str | Sequence[str] | None = "998443b68283"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The built-in classes when this migration was written.
BUILTIN = {
    "family": (
        "Parents, children, spouses, partners and siblings.",
        ["married_to", "parent_of", "partner_of", "sibling_of"],
    ),
    "employment": (
        "Who works for, manages, hires or fires whom.",
        [
            "board_member_of",
            "colleague_of",
            "fired",
            "head_of",
            "manages",
            "recruited",
            "works_for",
        ],
    ),
}


def upgrade() -> None:
    classes = op.create_table(
        "relationship_class",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    members = op.create_table(
        "relationship_class_kind",
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["class_id"], ["relationship_class.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("class_id", "kind"),
    )
    op.create_index(
        op.f("ix_relationship_class_kind_kind"),
        "relationship_class_kind",
        ["kind"],
        unique=False,
    )
    op.bulk_insert(
        classes,
        [
            {"id": i, "name": name, "builtin": True, "description": description}
            for i, (name, (description, _)) in enumerate(BUILTIN.items(), 1)
        ],
    )
    op.bulk_insert(
        members,
        [
            {"class_id": i, "kind": kind}
            for i, (_, kinds) in enumerate(BUILTIN.values(), 1)
            for kind in kinds
        ],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_relationship_class_kind_kind"), table_name="relationship_class_kind"
    )
    op.drop_table("relationship_class_kind")
    op.drop_table("relationship_class")

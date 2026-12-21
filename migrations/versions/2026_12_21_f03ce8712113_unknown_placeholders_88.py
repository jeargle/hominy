"""unknown placeholders (#88)

Revision ID: f03ce8712113
Revises: 4fa0c372853f
Create Date: 2026-12-21 05:20:16.082785

Schema: an ``unknown`` table for Unknown elements (placeholders for things
known to exist but not yet identified), and two columns on ``account``:
``unknown_owner_id`` and ``unknown_platform_id``, for an account whose owner
or platform is an Unknown.

No data changes: ``hominy-unknowns`` gives existing accounts with no owner or
no platform an Unknown, if wanted.

Downgrade drops the table and the columns, deleting every Unknown and the
relationships, notes and sources attached to them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f03ce8712113"
down_revision: str | Sequence[str] | None = "4fa0c372853f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "unknown",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.add_column(sa.Column("unknown_owner_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("unknown_platform_id", sa.Integer(), nullable=True)
        )
        batch_op.create_index(
            batch_op.f("ix_account_unknown_owner_id"), ["unknown_owner_id"]
        )
        batch_op.create_index(
            batch_op.f("ix_account_unknown_platform_id"), ["unknown_platform_id"]
        )
        batch_op.create_foreign_key(
            "fk_account_unknown_owner_id_unknown",
            "unknown",
            ["unknown_owner_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_account_unknown_platform_id_unknown",
            "unknown",
            ["unknown_platform_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    element = sa.table("element", sa.column("id", sa.Integer), sa.column("type"))
    relationship = sa.table(
        "relationship", sa.column("id"), sa.column("from_id"), sa.column("to_id")
    )
    unknowns = [
        r[0]
        for r in bind.execute(
            sa.select(element.c.id).where(element.c.type == "unknown")
        )
    ]
    rels = [
        r[0]
        for r in bind.execute(
            sa.select(relationship.c.id).where(
                relationship.c.from_id.in_(unknowns)
                | relationship.c.to_id.in_(unknowns)
            )
        )
    ]
    # SQLite may not enforce ON DELETE CASCADE, so delete what hangs off the
    # unknowns and their relationships by hand.
    gone = unknowns + rels
    bind.execute(sa.delete(relationship).where(relationship.c.id.in_(rels)))
    for name in ("note", "source", "project_element", "datafile_element"):
        table = sa.table(name, sa.column("element_id"))
        bind.execute(sa.delete(table).where(table.c.element_id.in_(gone)))
    views = sa.table("graph_view", sa.column("center_id"))
    bind.execute(
        sa.update(views).where(views.c.center_id.in_(gone)).values(center_id=None)
    )
    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_account_unknown_platform_id_unknown", type_="foreignkey"
        )
        batch_op.drop_constraint(
            "fk_account_unknown_owner_id_unknown", type_="foreignkey"
        )
        batch_op.drop_index(batch_op.f("ix_account_unknown_platform_id"))
        batch_op.drop_index(batch_op.f("ix_account_unknown_owner_id"))
        batch_op.drop_column("unknown_platform_id")
        batch_op.drop_column("unknown_owner_id")
    op.drop_table("unknown")
    bind.execute(sa.delete(element).where(element.c.id.in_(gone)))

"""source quote and method (#67)

Revision ID: 7c3f0a1e5d92
Revises: 5e7a1c9d2b40
Create Date: 2026-12-13 20:00:00.000000

Schema: ``source.quote`` (the exact supporting text) and ``source.method``
(how the fact was obtained, e.g. ``manual`` or ``import:maigret``).

Sources the Maigret and Sherlock importers made before this (their
description starts "Found by Maigret" or "Found by Sherlock") get
``import:maigret`` or ``import:sherlock`` as their method. Downgrade drops
both columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c3f0a1e5d92"
down_revision: str | Sequence[str] | None = "5e7a1c9d2b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOLS = ("Maigret", "Sherlock")


def upgrade() -> None:
    with op.batch_alter_table("source", schema=None) as batch_op:
        batch_op.add_column(sa.Column("quote", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("method", sa.String(length=64), nullable=True))

    source = sa.table(
        "source", sa.column("description", sa.Text), sa.column("method", sa.String)
    )
    for tool in TOOLS:
        op.get_bind().execute(
            sa.update(source)
            .where(source.c.description.like(f"Found by {tool}%"))
            .values(method=f"import:{tool.lower()}")
        )


def downgrade() -> None:
    with op.batch_alter_table("source", schema=None) as batch_op:
        batch_op.drop_column("method")
        batch_op.drop_column("quote")

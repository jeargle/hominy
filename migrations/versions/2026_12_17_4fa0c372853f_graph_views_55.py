"""saved graph views (#55)

Revision ID: 4fa0c372853f
Revises: 3b8e2f6a9c14
Create Date: 2026-12-17 22:33:38.851391

Schema: ``graph_view``, a named, saved view of a project's graph (center,
depth, filters, layout settings and node positions). Names are unique within
a project; a view goes with its project, and loses its center (becoming a
view of the whole project) if the center element is deleted.

Downgrade drops the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4fa0c372853f"
down_revision: str | Sequence[str] | None = "3b8e2f6a9c14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "graph_view",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("center_id", sa.Integer(), nullable=True),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("nodes", sa.JSON(), nullable=False),
        sa.Column("edges", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["center_id"], ["element.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name"),
        sa.UniqueConstraint("uuid"),
    )
    op.create_index(
        op.f("ix_graph_view_project_id"), "graph_view", ["project_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_graph_view_project_id"), table_name="graph_view")
    op.drop_table("graph_view")

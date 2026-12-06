"""project membership rules (#42)

Revision ID: 8bf2de94e432
Revises: b998a0e3e73b
Create Date: 2026-12-06 20:18:22.466483

Schema: identifiers are unique per project now, not globally, so the unique
constraint on identifier (kind, value) becomes a plain index (the CRUD layer
checks uniqueness within each project).

Data:
- Every element other than projects and relationships must be in a project.
  Elements that aren't in any go into a new project named "Miscellaneous"
  (only created if there are such elements).
- Links between elements that share no project break the other rule. They
  aren't changed: each one is logged as a warning so they can be fixed by
  hand (``hominy.main.api.find_project_rule_violations`` lists them too).

Downgrade puts the unique constraint back; it fails if two identifiers in
different projects have the same kind and value. The Miscellaneous project
is kept.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8bf2de94e432"
down_revision: str | Sequence[str] | None = "b998a0e3e73b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

log = logging.getLogger("alembic.runtime.migration")

#: Names the unnamed unique constraint so batch mode can drop it.
NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}

DEFAULT_PROJECT = "Miscellaneous"

element = sa.Table(
    "element",
    sa.MetaData(),
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("uuid", sa.Uuid),
    sa.Column("type", sa.String),
    sa.Column("name", sa.String),
    sa.Column("description", sa.Text),
    sa.Column("created_at", sa.DateTime(timezone=True)),
    sa.Column("updated_at", sa.DateTime(timezone=True)),
)
project = sa.table("project", sa.column("id", sa.Integer))
project_element = sa.table(
    "project_element",
    sa.column("project_id", sa.Integer),
    sa.column("element_id", sa.Integer),
)

#: (table, from column, to column, kind) for every link between elements:
#: relationships and the direct references (see hominy.main.api.link_rows).
LINKS = [
    ("relationship", "from_id", "to_id", "kind"),
    ("account", "person_id", "id", "'has_account'"),
    ("account", "organization_id", "id", "'has_account'"),
    ("account", "id", "platform_id", "'on'"),
    ("account", "id", "identifier_id", "'username'"),
    ("platform", "id", "organization_id", "'run_by'"),
    ("organization", "id", "webpage_id", "'website'"),
    ("organization", "id", "user_webpage_id", "'user_pages'"),
    ("datafile_element", "datafile_id", "element_id", "'about'"),
]


def _orphan_ids(conn) -> list[int]:
    members = sa.select(project_element.c.element_id)
    return list(
        conn.scalars(
            sa.select(element.c.id)
            .where(
                element.c.type.not_in(["project", "relationship"]),
                element.c.id.not_in(members),
            )
            .order_by(element.c.id)
        )
    )


def _add_default_project(conn) -> None:
    orphans = _orphan_ids(conn)
    if not orphans:
        return
    now = datetime.now(UTC)
    project_id = conn.execute(
        element.insert().values(
            uuid=uuid4(),
            type="project",
            name=DEFAULT_PROJECT,
            description="Elements that weren't in any project when project"
            " membership became required.",
            created_at=now,
            updated_at=now,
        )
    ).inserted_primary_key[0]
    conn.execute(project.insert().values(id=project_id))
    conn.execute(
        project_element.insert(),
        [{"project_id": project_id, "element_id": e} for e in orphans],
    )
    log.warning(
        "Put %d element(s) that weren't in any project into %r.",
        len(orphans),
        DEFAULT_PROJECT,
    )


def _report_cross_project_links(conn) -> None:
    for table, src, dst, kind in LINKS:
        rows = conn.execute(
            sa.text(
                f"SELECT f.type, f.name, t.type, t.name, {kind} FROM {table} AS l"
                f" JOIN element AS f ON f.id = l.{src}"
                f" JOIN element AS t ON t.id = l.{dst}"
                " WHERE f.type != 'relationship' AND t.type != 'relationship'"
                " AND NOT EXISTS (SELECT 1 FROM project_element AS a"
                "  JOIN project_element AS b ON a.project_id = b.project_id"
                f"  WHERE a.element_id = l.{src} AND b.element_id = l.{dst})"
            )
        )
        for from_type, from_name, to_type, to_name, link_kind in rows:
            log.warning(
                "%s %r and %s %r are linked (%s) but share no project;"
                " fix this by hand.",
                from_type,
                from_name,
                to_type,
                to_name,
                link_kind,
            )


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table(
        "identifier", schema=None, naming_convention=NAMING
    ) as batch_op:
        batch_op.drop_constraint("uq_identifier_kind", type_="unique")
        batch_op.create_index(
            "ix_identifier_kind_value", ["kind", "value"], unique=False
        )

    conn = op.get_bind()
    _add_default_project(conn)
    _report_cross_project_links(conn)


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()
    duplicates = conn.execute(
        sa.text(
            "SELECT kind, value FROM identifier GROUP BY kind, value"
            " HAVING count(*) > 1"
        )
    ).all()
    if duplicates:
        listed = ", ".join(f"{k} {v!r}" for k, v in duplicates[:10])
        raise RuntimeError(
            "Can't downgrade: identifiers in different projects share a kind"
            f" and value ({listed}). Merge or delete them first."
        )
    with op.batch_alter_table(
        "identifier", schema=None, naming_convention=NAMING
    ) as batch_op:
        batch_op.drop_index("ix_identifier_kind_value")
        batch_op.create_unique_constraint("uq_identifier_kind", ["kind", "value"])

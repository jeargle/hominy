"""relationships, identifiers, platforms, provenance, projects (#32)

Revision ID: b998a0e3e73b
Revises: 2d1c6bc30110
Create Date: 2026-12-05 21:50:25.102352

Schema: adds the identifier, platform, project, project_element, relationship
and source tables; accounts get platform_id and identifier_id instead of
webpage_id; the person_place, organization_place and person_link tables go.

Data:
- person_place and organization_place rows become "located_at"
  relationships, person_link rows become relationships whose kind is the
  link's label (or "related_to" if it had none).
- Each webpage used by an account becomes a platform with the same name, url
  and description (owned by the organization that used it as its webpage or
  user webpage, if any); the accounts point to the new platform. The webpage
  itself is kept.
- Each account name becomes a username identifier (shared by accounts with
  the same name), and the account points to it.

Downgrade puts "located_at" relationships between people/organizations and
places back into the link tables and person-to-person relationships into
person_link; other new data (identifiers, platforms, sources, projects,
account to webpage links) is dropped.
"""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b998a0e3e73b"
down_revision: str | Sequence[str] | None = "2d1c6bc30110"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


element = sa.Table(
    "element",
    sa.MetaData(),
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("uuid", sa.Uuid),
    sa.Column("type", sa.String),
    sa.Column("name", sa.String),
    sa.Column("url", sa.String),
    sa.Column("description", sa.Text),
    sa.Column("created_at", sa.DateTime(timezone=True)),
    sa.Column("updated_at", sa.DateTime(timezone=True)),
)
relationship = sa.table(
    "relationship",
    sa.column("id", sa.Integer),
    sa.column("from_id", sa.Integer),
    sa.column("to_id", sa.Integer),
    sa.column("kind", sa.String),
)
identifier = sa.table(
    "identifier",
    sa.column("id", sa.Integer),
    sa.column("kind", sa.String),
    sa.column("value", sa.String),
)
platform = sa.table(
    "platform",
    sa.column("id", sa.Integer),
    sa.column("profile_url", sa.String),
    sa.column("organization_id", sa.Integer),
)
account = sa.table(
    "account",
    sa.column("id", sa.Integer),
    sa.column("webpage_id", sa.Integer),
    sa.column("platform_id", sa.Integer),
    sa.column("identifier_id", sa.Integer),
)
person_place = sa.table(
    "person_place",
    sa.column("person_id", sa.Integer),
    sa.column("place_id", sa.Integer),
)
organization_place = sa.table(
    "organization_place",
    sa.column("organization_id", sa.Integer),
    sa.column("place_id", sa.Integer),
)
person_link = sa.table(
    "person_link",
    sa.column("from_person_id", sa.Integer),
    sa.column("to_person_id", sa.Integer),
    sa.column("label", sa.String),
)
organization = sa.table(
    "organization",
    sa.column("id", sa.Integer),
    sa.column("webpage_id", sa.Integer),
    sa.column("user_webpage_id", sa.Integer),
)


def _new_element(conn, type_: str, **values) -> int:
    now = datetime.now(UTC)
    result = conn.execute(
        element.insert().values(
            uuid=uuid4(), type=type_, created_at=now, updated_at=now, **values
        )
    )
    return result.inserted_primary_key[0]


def _add_relationship(conn, from_id: int, to_id: int, kind: str) -> None:
    rel_id = _new_element(conn, "relationship")
    conn.execute(
        relationship.insert().values(id=rel_id, from_id=from_id, to_id=to_id, kind=kind)
    )


def _kind(label: str | None) -> str:
    label = (label or "").strip().lower().replace(" ", "_")
    return label[:64] or "related_to"


def _migrate_data_up(conn) -> None:
    for person_id, place_id in conn.execute(sa.select(person_place)).all():
        _add_relationship(conn, person_id, place_id, "located_at")
    for org_id, place_id in conn.execute(sa.select(organization_place)).all():
        _add_relationship(conn, org_id, place_id, "located_at")
    for from_id, to_id, label in conn.execute(sa.select(person_link)).all():
        _add_relationship(conn, from_id, to_id, _kind(label))

    # Webpages used by accounts become platforms.
    webpage_ids = conn.scalars(
        sa.select(account.c.webpage_id)
        .where(account.c.webpage_id.is_not(None))
        .distinct()
    ).all()
    for webpage_id in webpage_ids:
        name, url, description = conn.execute(
            sa.select(element.c.name, element.c.url, element.c.description).where(
                element.c.id == webpage_id
            )
        ).one()
        org_id = conn.scalar(
            sa.select(organization.c.id)
            .where(
                (organization.c.user_webpage_id == webpage_id)
                | (organization.c.webpage_id == webpage_id)
            )
            .order_by(organization.c.id)
        )
        platform_id = _new_element(
            conn, "platform", name=name, url=url, description=description
        )
        conn.execute(platform.insert().values(id=platform_id, organization_id=org_id))
        conn.execute(
            account.update()
            .where(account.c.webpage_id == webpage_id)
            .values(platform_id=platform_id)
        )

    # Account names become username identifiers.
    accounts = conn.execute(
        sa.select(account.c.id, element.c.name)
        .join(element, element.c.id == account.c.id)
        .where(element.c.name.is_not(None))
    ).all()
    identifier_ids: dict[str, int] = {}
    for account_id, name in accounts:
        value = re.sub(r"^@", "", name.strip())
        if not value:
            continue
        if value not in identifier_ids:
            identifier_id = _new_element(conn, "identifier", name=value)
            conn.execute(
                identifier.insert().values(
                    id=identifier_id, kind="username", value=value
                )
            )
            identifier_ids[value] = identifier_id
        conn.execute(
            account.update()
            .where(account.c.id == account_id)
            .values(identifier_id=identifier_ids[value])
        )


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "identifier",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "value"),
    )
    with op.batch_alter_table("identifier", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_identifier_kind"), ["kind"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_identifier_value"), ["value"], unique=False
        )

    op.create_table(
        "project",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "relationship",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("from_id", sa.Integer(), nullable=False),
        sa.Column("to_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["from_id"], ["element.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("relationship", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_relationship_from_id"), ["from_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_relationship_kind"), ["kind"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_relationship_to_id"), ["to_id"], unique=False
        )

    op.create_table(
        "project_element",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("element_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["element_id"], ["element.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "element_id"),
    )
    with op.batch_alter_table("project_element", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_project_element_element_id"), ["element_id"], unique=False
        )

    op.create_table(
        "source",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("element_id", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column("datafile_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
        sa.ForeignKeyConstraint(["datafile_id"], ["datafile.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["element_id"], ["element.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("source", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_source_element_id"), ["element_id"], unique=False
        )

    op.create_table(
        "platform",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profile_url", sa.String(), nullable=True),
        sa.Column("organization_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["id"], ["element.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.add_column(sa.Column("platform_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("identifier_id", sa.Integer(), nullable=True))

    _migrate_data_up(op.get_bind())

    # SQLite rebuilds the table; the foreign key on webpage_id goes with it.
    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.create_foreign_key(
            "fk_account_platform_id_platform",
            "platform",
            ["platform_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_account_identifier_id_identifier",
            "identifier",
            ["identifier_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.drop_column("webpage_id")
        batch_op.create_index(
            batch_op.f("ix_account_identifier_id"), ["identifier_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_account_platform_id"), ["platform_id"], unique=False
        )

    op.drop_table("person_link")
    op.drop_table("person_place")
    op.drop_table("organization_place")


def _migrate_data_down(conn) -> None:
    """Put relationships that fit the old link tables back into them."""
    person = sa.table("person", sa.column("id", sa.Integer))
    place = sa.table("place", sa.column("id", sa.Integer))
    rels = conn.execute(
        sa.select(relationship.c.from_id, relationship.c.to_id, relationship.c.kind)
    ).all()
    people = set(conn.scalars(sa.select(person.c.id)))
    places = set(conn.scalars(sa.select(place.c.id)))
    orgs = set(conn.scalars(sa.select(organization.c.id)))
    done = set()
    for from_id, to_id, kind in rels:
        if kind == "located_at" and to_id in places and from_id in people:
            row = ("pp", from_id, to_id)
            values = {"person_id": from_id, "place_id": to_id}
            table = person_place
        elif kind == "located_at" and to_id in places and from_id in orgs:
            row = ("op", from_id, to_id)
            values = {"organization_id": from_id, "place_id": to_id}
            table = organization_place
        elif from_id in people and to_id in people:
            row = ("pl", from_id, to_id)
            values = {"from_person_id": from_id, "to_person_id": to_id, "label": kind}
            table = person_link
        else:
            continue
        if row not in done:
            done.add(row)
            conn.execute(table.insert().values(**values))


def downgrade() -> None:
    """Downgrade schema (lossy: see the module docstring)."""
    op.create_table(
        "organization_place",
        sa.Column("organization_id", sa.INTEGER(), nullable=False),
        sa.Column("place_id", sa.INTEGER(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["place_id"], ["place.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("organization_id", "place_id"),
    )
    op.create_table(
        "person_place",
        sa.Column("person_id", sa.INTEGER(), nullable=False),
        sa.Column("place_id", sa.INTEGER(), nullable=False),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["place_id"], ["place.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("person_id", "place_id"),
    )
    op.create_table(
        "person_link",
        sa.Column("from_person_id", sa.INTEGER(), nullable=False),
        sa.Column("to_person_id", sa.INTEGER(), nullable=False),
        sa.Column("label", sa.VARCHAR(), nullable=True),
        sa.ForeignKeyConstraint(["from_person_id"], ["person.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_person_id"], ["person.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("from_person_id", "to_person_id"),
    )
    conn = op.get_bind()
    _migrate_data_down(conn)

    with op.batch_alter_table("account", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_account_platform_id"))
        batch_op.drop_index(batch_op.f("ix_account_identifier_id"))
        batch_op.drop_constraint("fk_account_platform_id_platform", type_="foreignkey")
        batch_op.drop_constraint(
            "fk_account_identifier_id_identifier", type_="foreignkey"
        )
        batch_op.drop_column("identifier_id")
        batch_op.drop_column("platform_id")
        batch_op.add_column(sa.Column("webpage_id", sa.INTEGER(), nullable=True))
        batch_op.create_foreign_key(
            "fk_account_webpage_id_webpage",
            "webpage",
            ["webpage_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Remove the Element rows of the types that no longer exist.
    conn.execute(
        element.delete().where(
            element.c.type.in_(["relationship", "identifier", "platform", "project"])
        )
    )
    op.drop_table("platform")
    op.drop_table("source")
    op.drop_table("project_element")
    op.drop_table("relationship")
    op.drop_table("project")
    op.drop_table("identifier")

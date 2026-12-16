"""Relationship classes (#78): named sets of relationship kinds, built-in
and added, through the API, the JSON routes and the web UI."""

import sqlite3

import pytest
from alembic import command
from alembic.config import Config

from hominy.main.api import DuplicateError, InvalidValueError, NotFoundError
from hominy.organization.api import create_organization
from hominy.person.api import create_person
from hominy.relationship import kinds
from hominy.relationship.api import (
    class_kinds,
    create_relationship,
    create_relationship_class,
    create_relationship_kind,
    delete_relationship_class,
    delete_relationship_kind,
    request_relationship_class,
    request_relationship_class_list,
    request_relationship_kind,
    request_relationships,
    update_relationship_class,
)


@pytest.fixture
def some(session, project):
    p = [project]
    ann = create_person(session, project_uuids=p, name="ann")
    bob = create_person(session, project_uuids=p, name="bob")
    acme = create_organization(session, project_uuids=p, name="acme")
    for a, kind, b in [
        (ann, "parent_of", bob),
        (bob, "works_for", acme),
        (ann, "knows", bob),
    ]:
        create_relationship(session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind=kind)
    return {"ann": ann, "bob": bob, "acme": acme}


def test_builtin_classes(session):
    for _, class_kinds_ in kinds.BUILTIN_CLASSES.values():
        assert set(class_kinds_) <= set(kinds.KINDS)
    found = request_relationship_class_list(session)
    assert [c["name"] for c in found] == ["employment", "family"]
    family = request_relationship_class(session, "family")
    assert family["builtin"] and family["count"] == 0
    assert family["kinds"] == ["married_to", "parent_of", "partner_of", "sibling_of"]
    assert "works_for" in class_kinds(session, "employment")
    assert request_relationship_kind(session, "manages")["classes"] == ["employment"]


def test_custom_class(session, some):
    made = create_relationship_class(
        session, "Close Ties", ["knows", "parent_of", "knows"], "people close by"
    )
    assert made == {
        "name": "close_ties",
        "kinds": ["knows", "parent_of"],
        "builtin": False,
        "description": "people close by",
        "count": 2,
    }
    # Classes overlap: parent_of is in two.
    assert request_relationship_kind(session, "parent_of")["classes"] == [
        "close_ties",
        "family",
    ]
    by_class = request_relationships(session, rel_class="family")
    assert [r["kind"] for r in by_class] == ["parent_of"]
    assert len(request_relationships(session, rel_class="close_ties")) == 2

    updated = update_relationship_class(session, "close_ties", kinds=["knows"])
    assert updated["kinds"] == ["knows"] and updated["count"] == 1
    assert updated["description"] == "people close by"
    updated = update_relationship_class(session, "close_ties", description="")
    assert updated["description"] is None and updated["kinds"] == ["knows"]
    delete_relationship_class(session, "close_ties")
    with pytest.raises(NotFoundError):
        request_relationship_class(session, "close_ties")
    # Its kinds and relationships stay.
    assert len(request_relationships(session)) == 3


def test_class_errors(session):
    with pytest.raises(DuplicateError):
        create_relationship_class(session, "family", ["knows"])
    with pytest.raises(InvalidValueError, match="at least one kind"):
        create_relationship_class(session, "x", [])
    with pytest.raises(InvalidValueError, match="unknown relationship kind"):
        create_relationship_class(session, "x", ["knows", "nope"])
    with pytest.raises(InvalidValueError, match="built-in class"):
        delete_relationship_class(session, "family")
    with pytest.raises(NotFoundError):
        update_relationship_class(session, "nope", kinds=["knows"])
    with pytest.raises(NotFoundError):
        request_relationships(session, rel_class="nope")


def test_builtin_class_can_change(session):
    create_relationship_kind(session, "step_parent_of", ["person"])
    family = update_relationship_class(
        session,
        "family",
        kinds=[*class_kinds(session, "family"), "step_parent_of"],
    )
    assert "step_parent_of" in family["kinds"] and family["builtin"]
    # Deleting a custom kind takes it out of its classes.
    delete_relationship_kind(session, "step_parent_of")
    assert "step_parent_of" not in class_kinds(session, "family")


def test_class_routes(client, some):
    listed = client.get("/api/relationships/classes")
    assert listed.status_code == 200
    assert {c["name"] for c in listed.json()} == {"employment", "family"}
    made = client.post(
        "/api/relationships/classes", json={"name": "social", "kinds": ["knows"]}
    )
    assert made.status_code == 201 and made.json()["count"] == 1
    assert client.get("/api/relationships/classes/social").json()["kinds"] == ["knows"]
    changed = client.patch(
        "/api/relationships/classes/social", json={"kinds": ["knows", "friend_of"]}
    )
    assert changed.json()["kinds"] == ["friend_of", "knows"]
    by_class = client.get("/api/relationships", params={"class": "employment"})
    assert [r["kind"] for r in by_class.json()] == ["works_for"]
    assert client.post(
        "/api/relationships/classes", json={"name": "y", "kinds": ["nope"]}
    ).status_code in (400, 422)
    assert client.delete("/api/relationships/classes/family").status_code in (
        400,
        422,
    )
    assert client.delete("/api/relationships/classes/social").status_code == 204
    assert client.get("/api/relationships/classes/social").status_code == 404


def test_classes_page(client, session, some, project):
    page = client.get("/relationship-classes")
    assert page.status_code == 200 and "employment" in page.text
    made = client.post(
        "/relationship-classes",
        data={"name": "Social", "kinds": ["knows", "friend_of"]},
        follow_redirects=False,
    )
    assert made.status_code == 303
    assert request_relationship_class(session, "social")["kinds"] == [
        "friend_of",
        "knows",
    ]
    # Same name again: changes it.
    client.post("/relationship-classes", data={"name": "social", "kinds": ["knows"]})
    assert request_relationship_class(session, "social")["kinds"] == ["knows"]
    edit = client.get("/relationship-classes?edit=social").text
    assert 'value="social"' in edit and "Change the class social" in edit
    bad = client.post("/relationship-classes", data={"name": "x"})
    assert "at least one kind" in bad.text
    builtin = client.post("/relationship-classes/family/delete")
    assert "built-in" in builtin.text
    client.post("/relationship-classes/social/delete")
    with pytest.raises(NotFoundError):
        request_relationship_class(session, "social")
    # Kinds page lists classes; relationships filter by class.
    assert "/relationships?class=family" in client.get("/relationship-kinds").text
    rows = client.get(
        "/relationships?class=employment",
        headers={"HX-Request": "true", "HX-Target": "rows"},
    ).text
    assert "works_for" in rows and "parent_of" not in rows
    inside = client.get(f"/projects/{project}/relationship-classes")
    assert inside.status_code == 200


def test_migration_adds_builtin_classes(tmp_path):
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{tmp_path / 'm.db'}")
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    db = sqlite3.connect(tmp_path / "m.db")
    rows = db.execute(
        "SELECT c.name, k.kind FROM relationship_class c"
        " JOIN relationship_class_kind k ON k.class_id = c.id"
    ).fetchall()
    db.close()
    found: dict[str, set] = {}
    for name, kind in rows:
        found.setdefault(name, set()).add(kind)
    assert found == {
        name: set(class_kinds_)
        for name, (_, class_kinds_) in kinds.BUILTIN_CLASSES.items()
    }
    command.downgrade(config, "998443b68283")

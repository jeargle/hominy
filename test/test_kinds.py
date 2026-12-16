"""Relationship kinds limited to element-type pairs (#50): built-in and
custom kinds, API validation, and the filtered pickers in the web UI."""

import sqlite3
import uuid

import pytest
from alembic import command
from alembic.config import Config

from hominy.identifier.api import create_identifier
from hominy.main.api import (
    DuplicateError,
    InvalidValueError,
    NotFoundError,
    request_graph,
)
from hominy.organization.api import create_organization
from hominy.person.api import create_person, request_people
from hominy.place.api import create_place
from hominy.relationship import kinds
from hominy.relationship.api import (
    create_relationship,
    create_relationship_kind,
    delete_relationship_kind,
    kind_rules,
    request_relationship,
    request_relationship_kind,
    request_relationship_kind_list,
    update_relationship,
    update_relationship_kind,
)
from hominy.relationship.models import Relationship
from hominy.ui import forms

HX = {"HX-Request": "true"}


@pytest.fixture
def some(session, project):
    p = [project]
    return {
        "ann": create_person(session, project_uuids=p, name="ann"),
        "bob": create_person(session, project_uuids=p, name="bob"),
        "acme": create_organization(session, project_uuids=p, name="acme"),
        "austin": create_place(session, project_uuids=p, name="austin"),
        "email": create_identifier(
            session, project_uuids=p, kind="email", value="ann@example.com"
        ),
    }


def link(session, some, a, kind, b):
    return create_relationship(
        session, from_uuid=some[a]["uuid"], to_uuid=some[b]["uuid"], kind=kind
    )


#
# The registry
#


def test_builtin_kinds():
    assert {
        "married_to",
        "partner_of",
        "sibling_of",
        "friend_of",
        "knows",
        "colleague_of",
        "interacts_with",
        "related_to",
    } == kinds.UNDIRECTED_KINDS
    for rule in kinds.KINDS.values():
        assert rule.from_types <= kinds.ANY and rule.to_types <= kinds.ANY
        if rule.undirected:
            assert rule.from_types == rule.to_types
    # Every "add linked" default is allowed.
    for (new, viewed), (kind, direction) in forms.LINK_DEFAULTS.items():
        ends = (viewed, new) if direction == "from" else (new, viewed)
        assert kinds.KINDS[kind].allows(*ends), kind


def test_kinds_for():
    rules = kinds.KINDS
    org = kinds.kind_names_for(rules, "organization")
    assert "located_in" in org and "member_of" in org
    assert "married_to" not in org and "parent_of" not in org
    to_place = kinds.kind_names_for(rules, "person", "place")
    assert "lived_in" in to_place and "related_to" in to_place
    assert "married_to" not in to_place and "works_for" not in to_place
    both = kinds.kinds_for(rules, "person", "person")
    parent = [k for k in both if k["kind"] == "parent_of"]
    assert [k["direction"] for k in parent] == ["from", "to"]
    married = [k for k in both if k["kind"] == "married_to"]
    assert len(married) == 1 and married[0]["undirected"]


#
# Validation
#


def test_builtin_kinds_check_end_types(session, some):
    link(session, some, "ann", "married_to", "bob")
    link(session, some, "acme", "located_in", "austin")
    link(session, some, "ann", "uses", "email")
    with pytest.raises(InvalidValueError, match="married_to links a person"):
        link(session, some, "ann", "married_to", "austin")
    with pytest.raises(InvalidValueError, match="not from a place to a organization"):
        link(session, some, "austin", "located_in", "acme")
    with pytest.raises(InvalidValueError, match="parent_of"):
        link(session, some, "acme", "Parent Of", "bob")
    # Nothing half-made was left behind.
    assert len(session.query(Relationship).all()) == 3


def test_unknown_kind_is_refused(session, some):
    with pytest.raises(InvalidValueError, match="unknown relationship kind 'mentors'"):
        link(session, some, "ann", "mentors", "bob")


def test_changing_kind_or_end_is_checked(session, some):
    rel = link(session, some, "ann", "knows", "bob")
    with pytest.raises(InvalidValueError):
        update_relationship(session, rel["uuid"], kind="lives_at")
    with pytest.raises(InvalidValueError):
        update_relationship(session, rel["uuid"], to_uuid=some["austin"]["uuid"])
    assert request_relationship(session, rel["uuid"])["kind"] == "knows"
    update_relationship(session, rel["uuid"], kind="parent_of")


def test_older_misfits_stay_editable(session, some):
    """A relationship saved before the rules can still get dates and notes."""
    rel = link(session, some, "ann", "knows", "bob")
    obj = session.get(Relationship, session.query(Relationship).one().id)
    obj.kind = "lives_at"  # person -> person: not allowed any more
    session.commit()
    update_relationship(session, rel["uuid"], description="from the old db")
    with pytest.raises(InvalidValueError):
        update_relationship(session, rel["uuid"], kind="lives_at")


#
# Custom kinds
#


def test_custom_kind(session, some):
    made = create_relationship_kind(
        session, "Mentors", ["person"], ["person", "organization"]
    )
    assert made == {
        "name": "mentors",
        "from_types": ["person"],
        "to_types": ["organization", "person"],
        "undirected": False,
        "builtin": False,
        "description": None,
        "count": 0,
        "classes": [],
    }
    link(session, some, "ann", "mentors", "acme")
    with pytest.raises(InvalidValueError, match="mentors goes from a person"):
        link(session, some, "acme", "mentors", "ann")
    assert request_relationship_kind(session, "mentors")["count"] == 1
    assert "mentors" in kind_rules(session)
    assert "mentors" in forms.relationship_kinds(session, "organization", "person")
    assert "mentors" not in forms.relationship_kinds(session, "place")


def test_custom_kind_rules(session, some):
    with pytest.raises(DuplicateError):
        create_relationship_kind(session, "knows", ["person"])
    with pytest.raises(InvalidValueError, match="at least one type"):
        create_relationship_kind(session, "x", [])
    with pytest.raises(InvalidValueError, match="not types a relationship"):
        create_relationship_kind(session, "x", ["project"])
    with pytest.raises(InvalidValueError, match="same types at both ends"):
        create_relationship_kind(session, "x", ["person"], ["place"], undirected=True)
    with pytest.raises(InvalidValueError, match="built-in"):
        update_relationship_kind(session, "knows", from_types=["place"])
    with pytest.raises(InvalidValueError, match="built-in"):
        delete_relationship_kind(session, "knows")
    with pytest.raises(NotFoundError):
        delete_relationship_kind(session, "nope")
    assert not [k for k in request_relationship_kind_list(session) if not k["builtin"]]


def test_custom_undirected_kind(session, some):
    create_relationship_kind(
        session, "rivals", ["person", "organization"], undirected=True
    )
    rel = link(session, some, "acme", "rivals", "ann")
    assert rel["undirected"]
    graph = request_graph(session, some["ann"]["uuid"])
    assert [e["undirected"] for e in graph["edges"]] == [True]


def test_update_and_delete_custom_kind(session, some):
    create_relationship_kind(session, "mentors", ["person"], ["person"])
    rel = link(session, some, "ann", "mentors", "bob")
    with pytest.raises(InvalidValueError, match="1 existing mentors"):
        update_relationship_kind(session, "mentors", to_types=["organization"])
    updated = update_relationship_kind(
        session, "mentors", to_types=["person", "organization"], description="d"
    )
    assert updated["to_types"] == ["organization", "person"]
    assert updated["from_types"] == ["person"] and updated["description"] == "d"
    with pytest.raises(InvalidValueError, match="1 relationship"):
        delete_relationship_kind(session, "mentors")
    from hominy.relationship.api import delete_relationship

    delete_relationship(session, rel["uuid"])
    delete_relationship_kind(session, "mentors")
    with pytest.raises(NotFoundError):
        request_relationship_kind(session, "mentors")


#
# JSON API
#


def test_kinds_api(client, session, some):
    listed = client.get("/api/relationships/kinds").json()
    married = next(k for k in listed if k["name"] == "married_to")
    assert married["from_types"] == ["person"] and married["undirected"]
    assert married["builtin"]

    body = {"name": "mentors", "from_types": ["person"]}
    made = client.post("/api/relationships/kinds", json=body)
    assert made.status_code == 201, made.text
    assert made.json()["to_types"] == ["person"]
    assert client.post("/api/relationships/kinds", json=body).status_code == 409
    bad = client.post("/api/relationships/kinds", json={"name": "x", "from_types": []})
    assert bad.status_code == 422

    patched = client.patch(
        "/api/relationships/kinds/mentors", json={"to_types": ["organization"]}
    )
    assert patched.json()["to_types"] == ["organization"]
    assert client.get("/api/relationships/kinds/mentors").json()["name"] == "mentors"

    rel = client.post(
        "/api/relationships",
        json={
            "from_uuid": str(some["ann"]["uuid"]),
            "to_uuid": str(some["austin"]["uuid"]),
            "kind": "married_to",
        },
    )
    assert rel.status_code == 422 and "married_to" in rel.json()["detail"]

    assert client.delete("/api/relationships/kinds/mentors").status_code == 204
    assert client.get("/api/relationships/kinds/mentors").status_code == 404


#
# Web UI
#


def test_relationship_form_offers_fitting_kinds(client, some):
    org = client.get(f"/organizations/{some['acme']['uuid']}").text
    datalist = org[org.index('id="rel-kinds"') :]
    datalist = datalist[: datalist.index("</datalist>")]
    assert 'value="located_in" label="this → place"' in datalist
    assert 'value="member_of"' in datalist
    assert 'value="married_to"' not in datalist
    person = client.get(f"/people/{some['ann']['uuid']}").text
    assert 'value="married_to" label="this — person"' in person
    assert 'value="parent_of" label="person → this"' in person


def test_picker_filters_by_kind(client, session, some, project):
    create_person(session, project_uuids=[project], name="annex person")
    create_place(session, project_uuids=[project], name="annex place")

    def pick(**params):
        page = client.get(
            "/pick", params={"field": "other_uuid", "q": "annex", **params}
        )
        return page.text

    unfiltered = pick()
    assert "annex person" in unfiltered and "annex place" in unfiltered
    # this --parent_of--> other: a person.
    only_people = pick(kind="parent_of", direction="from")
    assert "annex person" in only_people and "annex place" not in only_people
    assert "parent_of: person only" in only_people
    # The relationship form's from/to pickers give the end directly.
    places = pick(kind="lives_at", end="to")
    assert "annex place" in places and "annex person" not in places
    # A kind with no rule (or not typed yet) doesn't filter.
    assert "annex place" in pick(kind="whatever", end="to")


def test_picker_is_wired_to_kind_inputs(client, some):
    page = client.get(f"/people/{some['ann']['uuid']}").text
    assert 'hx-include="#rel-kind, #rel-direction"' in page
    assert "change from:#rel-kind" in page
    form = client.get("/relationships/new").text
    assert '"end": "from"' in form and '"end": "to"' in form
    assert 'hx-include="#f-kind"' in form


def test_add_relationship_with_wrong_types(client, session, some):
    ann = some["ann"]["uuid"]
    page = client.post(
        f"/elements/{ann}/relationships",
        data={
            "direction": "from",
            "kind": "married_to",
            "other_uuid": str(some["austin"]["uuid"]),
        },
        headers=HX,
    )
    assert "married_to links a person to each other" in page.text
    assert session.query(Relationship).count() == 0


def test_add_linked_checks_kind_first(client, session, some, project):
    """A bad relationship in the "add linked" dialog creates nothing."""
    ann = some["ann"]["uuid"]
    dialog = client.get(f"/places/new?link={ann}", headers=HX).text
    kinds_list = dialog[dialog.index('id="link-kinds"') :]
    kinds_list = kinds_list[: kinds_list.index("</datalist>")]
    assert 'value="lived_in"' in kinds_list and 'value="knows"' not in kinds_list
    page = client.post(
        "/places/new",
        data={
            "name": "nowhere",
            "project_uuids": str(project),
            "link_uuid": str(ann),
            "link_kind": "married_to",
            "link_direction": "from",
        },
        headers=HX,
    )
    assert "married_to links a person" in page.text
    assert session.query(Relationship).count() == 0
    from hominy.place.api import request_places

    assert [p["name"] for p in request_places(session)] == ["austin"]
    assert len(request_people(session)) == 2


def test_kinds_page(client, session, some):
    page = client.get("/relationship-kinds")
    assert page.status_code == 200 and "married_to" in page.text
    made = client.post(
        "/relationship-kinds",
        data={"name": "Mentors", "from_types": ["person"], "to_types": ["person"]},
        follow_redirects=False,
    )
    assert made.status_code == 303
    assert request_relationship_kind(session, "mentors")["to_types"] == ["person"]
    # Same name again: changes it.
    client.post(
        "/relationship-kinds",
        data={
            "name": "mentors",
            "from_types": ["person"],
            "to_types": ["organization"],
        },
    )
    assert request_relationship_kind(session, "mentors")["to_types"] == ["organization"]
    edit = client.get("/relationship-kinds?edit=mentors").text
    assert 'value="mentors"' in edit and "Change a custom kind" in edit
    bad = client.post("/relationship-kinds", data={"name": "x"})
    assert "at least one type" in bad.text
    builtin = client.post(
        "/relationship-kinds", data={"name": "knows", "from_types": ["place"]}
    )
    assert "built-in" in builtin.text
    client.post("/relationship-kinds/mentors/delete")
    with pytest.raises(NotFoundError):
        request_relationship_kind(session, "mentors")
    # Also inside a project, and linked from the relationships list.
    assert (
        client.get(
            f"/projects/{some['ann']['project_uuids'][0]}/relationship-kinds"
        ).status_code
        == 200
    )
    assert 'href="/relationship-kinds"' in client.get("/relationships").text


#
# Importing and migrating
#


def test_dataset_with_custom_kinds(session):
    from hominy.importer.api import import_dataset

    data = {
        "project": {"name": "kinds"},
        "elements": {
            "a": {"type": "person", "name": "a"},
            "b": {"type": "person", "name": "b"},
        },
        "kinds": [{"name": "mentors", "from_types": ["person"]}],
        "relationships": [{"from": "a", "kind": "mentors", "to": "b"}],
    }
    assert import_dataset(session, data)["relationships"] == 1
    assert request_relationship_kind(session, "mentors")["count"] == 1
    bad = dict(data, project={"name": "kinds 2"})
    bad["kinds"] = [{"name": "teaches", "from_types": ["place"]}]
    bad["relationships"] = [{"from": "a", "kind": "teaches", "to": "b"}]
    with pytest.raises(InvalidValueError):
        import_dataset(session, bad)
    with pytest.raises(NotFoundError):
        request_relationship_kind(session, "teaches")


def _insert(db, id_, type_):
    db.execute(
        "INSERT INTO element (id, uuid, type, name, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
        (id_, uuid.uuid4().hex, type_, f"{type_} {id_}"),
    )


def test_migration_registers_kinds_in_use(tmp_path, caplog):
    db_path = tmp_path / "m.db"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    config.attributes["configure_logger"] = False
    command.upgrade(config, "8bf2de94e432")
    db = sqlite3.connect(db_path)
    for id_, type_ in [(1, "person"), (2, "person"), (3, "place")]:
        _insert(db, id_, type_)
    rels = [(10, 1, 2, "mentors"), (11, 1, 3, "mentors"), (12, 1, 3, "married_to")]
    for id_, a, b, kind in rels:
        _insert(db, id_, "relationship")
        db.execute(
            "INSERT INTO relationship (id, from_id, to_id, kind) VALUES (?, ?, ?, ?)",
            (id_, a, b, kind),
        )
    db.commit()
    db.close()
    with caplog.at_level("WARNING"):
        command.upgrade(config, "head")
    assert "1 married_to relationship(s) link types" in caplog.text
    db = sqlite3.connect(db_path)
    assert db.execute(
        "SELECT name, from_types, to_types, undirected FROM relationship_kind"
    ).fetchall() == [("mentors", "person", "person,place", 0)]
    db.close()
    command.downgrade(config, "8bf2de94e432")

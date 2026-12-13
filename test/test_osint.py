"""Phase 2 CRUD layer: identifiers, relationships, sources, projects, search."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from hominy.datafile.api import create_datafile
from hominy.identifier.api import (
    add_alias,
    create_identifier,
    find_or_create_identifier,
    lookup_identifier,
    remove_alias,
    request_aliases,
    request_identifier,
    request_identifiers,
    request_name_list,
    request_same_value,
    update_identifier,
)
from hominy.main.api import (
    InvalidValueError,
    MissingFieldError,
    NotFoundError,
    ProjectRuleError,
    create_source,
    delete_source,
    find_project_rule_violations,
    get_element,
    request_elements,
    request_graph,
    request_sources,
    update_source,
)
from hominy.organization.api import create_organization
from hominy.person.api import (
    create_person,
    delete_person,
    request_person,
    update_person,
)
from hominy.person.models import Person
from hominy.place.api import create_place
from hominy.project.api import (
    add_to_project,
    create_project,
    delete_project,
    remove_from_project,
    request_project,
)
from hominy.project.models import Project
from hominy.relationship.api import (
    create_relationship,
    request_relationship,
    request_relationships,
    update_relationship,
)
from hominy.webpage.api import create_account, create_platform


@pytest.mark.parametrize(
    "kind, value, expected",
    [
        ("Email", " JD@Example.COM ", ("email", "jd@example.com")),
        ("domain", "Example.com.", ("domain", "example.com")),
        ("phone", "+1 (512) 555-0100", ("phone", "+15125550100")),
        ("username", "@JaneD", ("username", "JaneD")),
        ("pgp", " ABCD 1234 ", ("pgp", "ABCD 1234")),
        ("Name", "  Tricky   Dick ", ("name", "Tricky Dick")),
    ],
)
def test_identifier_normalized(session, kind, value, expected, project):
    identifier = create_identifier(
        session, project_uuids=[project], kind=kind, value=value
    )
    assert (identifier["kind"], identifier["value"]) == expected
    assert identifier["name"] == expected[1]


def test_identifiers_not_shared_by_default(session, project):
    case = get_element(session, Project, project)
    first = create_identifier(
        session, project_uuids=[project], kind="email", value="jd@example.com"
    )
    # The same value again is a new node, listed as a merge candidate.
    second = create_identifier(
        session, project_uuids=[project], kind="email", value="JD@example.com"
    )
    assert second["uuid"] != first["uuid"]
    assert [i["uuid"] for i in request_same_value(session, first["uuid"])] == [
        second["uuid"]
    ]
    # Same value, different kind isn't a candidate.
    create_identifier(
        session, project_uuids=[project], kind="username", value="jd@example.com"
    )
    assert len(request_same_value(session, second["uuid"])) == 1

    ann = create_person(session, project_uuids=[project], name="ann")
    bob = create_person(session, project_uuids=[project], name="bob")
    create_relationship(
        session, from_uuid=ann["uuid"], to_uuid=second["uuid"], kind="uses"
    )
    ann_obj = get_element(session, Person, ann["uuid"])
    bob_obj = get_element(session, Person, bob["uuid"])
    # Reused only for the owner that already holds it...
    found = find_or_create_identifier(
        session, "email", " Jd@Example.com", [case], owner=ann_obj
    )
    assert found.uuid == second["uuid"]
    # ...not for someone else, or no one...
    for owner in (bob_obj, None):
        other = find_or_create_identifier(
            session, "email", "jd@example.com", [case], owner=owner
        )
        assert other.uuid not in (first["uuid"], second["uuid"])
    # ...unless sharing is asked for.
    shared = find_or_create_identifier(
        session, "email", "jd@example.com", [case], owner=bob_obj, shared=True
    )
    assert shared.uuid == first["uuid"]


def test_account_usernames_follow_owner(session, project):
    ann = create_person(session, project_uuids=[project], name="ann")
    bob = create_person(session, project_uuids=[project], name="bob")
    acme = create_organization(session, project_uuids=[project], name="acme")
    sites = [
        create_platform(session, project_uuids=[project], name=n)["uuid"]
        for n in ("x", "reddit", "github")
    ]

    def account(platform, owner_key, owner):
        return create_account(
            session,
            project_uuids=[project],
            platform_uuid=platform,
            username="jd",
            **{owner_key: owner["uuid"]},
        )["identifier_uuid"]

    ann_x = account(sites[0], "person_uuid", ann)
    assert account(sites[1], "person_uuid", ann) == ann_x  # same person
    bob_x = account(sites[0], "person_uuid", bob)
    assert bob_x != ann_x
    acme_x = account(sites[2], "organization_uuid", acme)
    assert acme_x not in (ann_x, bob_x)
    assert account(sites[1], "organization_uuid", acme) == acme_x
    # Explicit sharing: give the identifier itself.
    shared = create_account(
        session,
        project_uuids=[project],
        platform_uuid=sites[2],
        identifier_uuid=ann_x,
        person_uuid=bob["uuid"],
    )
    assert shared["identifier_uuid"] == ann_x


def test_identifier_requires_kind_and_value(session, project):
    with pytest.raises(MissingFieldError):
        create_identifier(session, project_uuids=[project], kind="email")
    identifier = create_identifier(
        session, project_uuids=[project], kind="email", value="a@b.c"
    )
    with pytest.raises(MissingFieldError):
        update_identifier(session, identifier["uuid"], value=None)


def test_identifier_update_renormalizes(session, project):
    identifier = create_identifier(
        session, project_uuids=[project], kind="email", value="a@b.c"
    )
    updated = update_identifier(session, identifier["uuid"], value="NEW@B.C")
    assert (updated["value"], updated["name"]) == ("new@b.c", "new@b.c")
    named = update_identifier(session, identifier["uuid"], name="work email")
    renamed = update_identifier(session, named["uuid"], value="x@b.c")
    assert renamed["name"] == "work email"  # a custom name is kept


def test_request_identifiers_filters(session, project):
    create_identifier(
        session, project_uuids=[project], kind="email", value="jd@example.com"
    )
    create_identifier(session, project_uuids=[project], kind="username", value="jd")
    assert len(request_identifiers(session, q="jd")) == 2
    assert [i["kind"] for i in request_identifiers(session, kind="EMAIL")] == ["email"]


def test_relationship_crud(session, project):
    person = create_person(session, project_uuids=[project], name="jd")
    org = create_organization(session, project_uuids=[project], name="acme")
    rel = create_relationship(
        session,
        from_uuid=person["uuid"],
        to_uuid=org["uuid"],
        kind="Works For",
        start_date=date(2020, 1, 1),
    )
    assert rel["kind"] == "works_for"
    assert (rel["from_uuid"], rel["to_uuid"]) == (person["uuid"], org["uuid"])
    assert rel["type"] == "relationship"

    updated = update_relationship(session, rel["uuid"], end_date=date(2022, 6, 30))
    assert updated["start_date"] == date(2020, 1, 1)

    with pytest.raises(InvalidValueError):
        update_relationship(session, rel["uuid"], end_date=date(2019, 1, 1))
    with pytest.raises(ValidationError):
        create_relationship(
            session,
            from_uuid=person["uuid"],
            to_uuid=org["uuid"],
            kind="x",
            start_date=date(2020, 1, 1),
            end_date=date(2019, 1, 1),
        )
    with pytest.raises(MissingFieldError):
        create_relationship(session, from_uuid=person["uuid"], kind="knows")


def test_request_relationships_filters(session, project):
    a = create_person(session, project_uuids=[project], name="a")
    b = create_person(session, project_uuids=[project], name="b")
    home = create_place(session, project_uuids=[project], name="home")
    create_relationship(session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows")
    create_relationship(
        session, from_uuid=b["uuid"], to_uuid=home["uuid"], kind="lives_at"
    )
    assert len(request_relationships(session, element_uuid=b["uuid"])) == 2
    assert len(request_relationships(session, element_uuid=a["uuid"])) == 1
    assert [r["kind"] for r in request_relationships(session, kind="Lives at")] == [
        "lives_at"
    ]


def test_deleting_an_end_deletes_the_relationship(session, project):
    a = create_person(session, project_uuids=[project], name="a")
    b = create_person(session, project_uuids=[project], name="b")
    rel = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows"
    )
    delete_person(session, b["uuid"])
    with pytest.raises(NotFoundError):
        request_relationship(session, rel["uuid"])


def test_sources(session, project):
    person = create_person(session, project_uuids=[project], name="jd")
    shot = create_datafile(session, project_uuids=[project], name="shot.png")
    when = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    source = create_source(
        session,
        person["uuid"],
        url="https://example.com/jd",
        retrieved_at=when,
        confidence=0.8,
        datafile_uuid=shot["uuid"],
    )
    assert source["element_uuid"] == person["uuid"]
    assert source["retrieved_at"] == when
    assert source["datafile_uuid"] == shot["uuid"]

    with pytest.raises(ValidationError):
        create_source(session, person["uuid"], confidence=1.5)
    with pytest.raises(ValidationError):  # naive datetimes are ambiguous
        create_source(session, person["uuid"], retrieved_at=datetime(2026, 1, 1))

    assert (source["quote"], source["method"]) == (None, None)

    mined = create_source(
        session,
        person["uuid"],
        quote="Reach J. Doe at jd@example.com.",
        method="mining:regex-email",
        description="line 12",
    )
    assert mined["quote"] == "Reach J. Doe at jd@example.com."
    assert mined["method"] == "mining:regex-email"
    with pytest.raises(ValidationError):
        create_source(session, person["uuid"], method="x" * 65)

    updated = update_source(session, source["id"], confidence=0.3, datafile_uuid=None)
    assert (updated["confidence"], updated["datafile_uuid"]) == (0.3, None)
    assert updated["url"] == "https://example.com/jd"

    delete_source(session, source["id"])
    delete_source(session, mined["id"])
    assert request_sources(session, person["uuid"]) == []


def test_sources_on_relationships(session, project):
    a = create_person(session, project_uuids=[project], name="a")
    b = create_person(session, project_uuids=[project], name="b")
    rel = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows"
    )
    create_source(session, rel["uuid"], url="https://example.com/photo")
    assert len(request_sources(session, rel["uuid"])) == 1


def test_projects(session):
    case1 = create_project(session, name="case 1")
    case2 = create_project(session, name="case 2")
    a = create_person(session, project_uuids=[case1["uuid"]], name="a")
    b = create_person(session, project_uuids=[case2["uuid"]], name="b")

    add_to_project(session, case2["uuid"], a["uuid"], b["uuid"])
    add_to_project(session, case2["uuid"], a["uuid"])  # already there: no-op
    assert request_project(session, case2["uuid"])["element_uuids"] == [
        a["uuid"],
        b["uuid"],
    ]
    assert request_elements(session, q="a", type="person")[0]["project_uuids"] == [
        case1["uuid"],
        case2["uuid"],
    ]

    remove_from_project(session, case2["uuid"], a["uuid"])
    assert request_project(session, case2["uuid"])["element_uuids"] == [b["uuid"]]

    # A project with members can't be deleted; an empty one can.
    with pytest.raises(ProjectRuleError):
        delete_project(session, case1["uuid"])
    delete_person(session, a["uuid"])
    delete_project(session, case1["uuid"])
    assert len(request_elements(session, type="person")) == 1


def test_project_rules(session):
    case1 = create_project(session, name="case 1")
    case2 = create_project(session, name="case 2")
    a = create_person(session, project_uuids=[case1["uuid"]], name="a")
    b = create_person(session, project_uuids=[case2["uuid"]], name="b")

    with pytest.raises(ProjectRuleError, match="isn't in any project"):
        create_person(session, name="orphan")
    with pytest.raises(ProjectRuleError, match="share no project"):
        create_relationship(
            session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows"
        )
    with pytest.raises(ProjectRuleError, match="share no project"):
        create_account(
            session, project_uuids=[case2["uuid"]], person_uuid=a["uuid"], name="x"
        )
    # Removing an element from its only project is refused: delete it instead.
    with pytest.raises(ProjectRuleError, match="isn't in any project"):
        remove_from_project(session, case1["uuid"], a["uuid"])
    with pytest.raises(ProjectRuleError, match="isn't in any project"):
        update_person(session, a["uuid"], project_uuids=[])
    # Projects and relationships can't be members.
    with pytest.raises(ProjectRuleError):
        add_to_project(session, case1["uuid"], case2["uuid"])

    # Once both are in case 1 they can be linked, and then b can't leave it.
    add_to_project(session, case1["uuid"], b["uuid"])
    create_relationship(session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows")
    with pytest.raises(ProjectRuleError, match="share no project"):
        remove_from_project(session, case1["uuid"], b["uuid"])
    assert find_project_rule_violations(session) == []
    # A failed change leaves nothing behind.
    assert len(request_elements(session, type="person")) == 2
    assert request_person(session, b["uuid"])["project_uuids"] == [
        case1["uuid"],
        case2["uuid"],
    ]


def test_aliases(session, project):
    nixon = create_person(
        session, project_uuids=[project], name="Nixon", fullname="Richard Nixon"
    )
    uuid = nixon["uuid"]
    tricky = add_alias(session, uuid, " Tricky  Dick")
    assert (tricky["kind"], tricky["value"]) == ("name", "Tricky Dick")
    assert tricky["project_uuids"] == [project]
    assert add_alias(session, uuid, "Tricky Dick")["uuid"] == tricky["uuid"]
    add_alias(session, uuid, "RN")
    assert [a["value"] for a in request_aliases(session, uuid)] == [
        "Tricky Dick",
        "RN",
    ]
    [link] = request_relationships(session, element_uuid=tricky["uuid"])
    assert (link["from_uuid"], link["kind"]) == (uuid, "uses")
    assert request_name_list(session, uuid) == [
        "Nixon",
        "Richard Nixon",
        "Tricky Dick",
        "RN",
    ]

    # Another person with the same alias gets their own node.
    dick = create_person(session, project_uuids=[project], name="Dick")
    other = add_alias(session, dick["uuid"], "Tricky Dick")
    assert other["uuid"] != tricky["uuid"]
    assert [i["uuid"] for i in request_same_value(session, tricky["uuid"])] == [
        other["uuid"]
    ]

    # Removing an alias deletes its node unless someone else holds it.
    remove_alias(session, uuid, tricky["uuid"])
    assert [a["value"] for a in request_aliases(session, uuid)] == ["RN"]
    with pytest.raises(NotFoundError):
        request_identifier(session, tricky["uuid"])
    create_relationship(
        session, from_uuid=uuid, to_uuid=other["uuid"], kind="uses"
    )  # shared on purpose
    remove_alias(session, dick["uuid"], other["uuid"])
    assert request_identifier(session, other["uuid"])["value"] == "Tricky Dick"
    with pytest.raises(NotFoundError):
        remove_alias(session, dick["uuid"], other["uuid"])

    acme = create_organization(session, project_uuids=[project], name="Acme")
    add_alias(session, acme["uuid"], "Acme Corp.")
    assert request_name_list(session, acme["uuid"]) == ["Acme", "Acme Corp."]
    place = create_place(session, project_uuids=[project], name="Whittier")
    with pytest.raises(InvalidValueError):
        add_alias(session, place["uuid"], "W")
    with pytest.raises(MissingFieldError):
        add_alias(session, uuid, "   ")


def test_identifiers_are_per_project(session):
    case1 = create_project(session, name="case 1")["uuid"]
    case2 = create_project(session, name="case 2")["uuid"]
    one = create_identifier(session, project_uuids=[case1], kind="email", value="a@b.c")
    two = create_identifier(session, project_uuids=[case2], kind="email", value="a@b.c")
    assert one["uuid"] != two["uuid"]
    assert lookup_identifier(session, "email", "A@B.C", case2).uuid == two["uuid"]
    # Merge candidates only come from the identifier's own projects.
    assert request_same_value(session, two["uuid"]) == []
    update_identifier(session, two["uuid"], project_uuids=[case1, case2])
    assert [i["uuid"] for i in request_same_value(session, two["uuid"])] == [
        one["uuid"]
    ]
    assert request_same_value(session, two["uuid"], project_uuid=case2) == []


def test_search(session, project):
    jane = create_person(session, project_uuids=[project], name="Jane")
    create_person(session, project_uuids=[project], name="Janet")
    acme = create_organization(session, project_uuids=[project], name="Jane's Bakery")
    email = create_identifier(
        session, project_uuids=[project], kind="email", value="jane@example.com"
    )
    create_relationship(
        session, from_uuid=jane["uuid"], to_uuid=email["uuid"], kind="uses"
    )
    github = create_platform(session, project_uuids=[project], name="GitHub")
    account = create_account(
        session,
        project_uuids=[project],
        username="jdoe99",
        platform_uuid=github["uuid"],
        organization_uuid=acme["uuid"],
    )
    case = create_project(session, name="case", element_uuids=[jane["uuid"]])

    def names(**filters):
        return sorted(e["name"] for e in request_elements(session, **filters))

    assert names(q="jan", type="person") == ["Jane", "Janet"]
    assert names(project_uuid=case["uuid"]) == ["Jane"]
    assert names(identifier="jane@") == ["Jane", "jane@example.com"]
    assert names(identifier="jdoe") == ["Jane's Bakery", "jdoe99", "jdoe99"]
    assert names(identifier="jdoe", type="account") == [account["name"]]
    assert names(identifier="nobody") == []


def test_undirected_kinds(session, project):
    a = create_person(session, project_uuids=[project], name="a")
    b = create_person(session, project_uuids=[project], name="b")
    married = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="Married to"
    )
    parent = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="parent_of"
    )
    assert married["undirected"] and not parent["undirected"]
    # It follows the kind.
    assert (
        update_relationship(session, married["uuid"], kind="manages")["undirected"]
        is False
    )
    assert update_relationship(session, parent["uuid"], kind="sibling_of")["undirected"]
    edges = request_graph(session, a["uuid"])["edges"]
    assert {e["kind"]: e["undirected"] for e in edges} == {
        "manages": False,
        "sibling_of": True,
    }

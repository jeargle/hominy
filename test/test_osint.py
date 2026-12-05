"""Phase 2 CRUD layer: identifiers, relationships, sources, projects, search."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from hominy.datafile.api import create_datafile
from hominy.identifier.api import (
    create_identifier,
    find_or_create_identifier,
    request_identifiers,
    update_identifier,
)
from hominy.main.api import (
    DuplicateError,
    InvalidValueError,
    MissingFieldError,
    NotFoundError,
    create_source,
    delete_source,
    request_elements,
    request_sources,
    update_source,
)
from hominy.organization.api import create_organization
from hominy.person.api import create_person, delete_person
from hominy.place.api import create_place
from hominy.project.api import (
    add_to_project,
    create_project,
    delete_project,
    remove_from_project,
    request_project,
)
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
    ],
)
def test_identifier_normalized(session, kind, value, expected):
    identifier = create_identifier(session, kind=kind, value=value)
    assert (identifier["kind"], identifier["value"]) == expected
    assert identifier["name"] == expected[1]


def test_identifier_unique_after_normalizing(session):
    first = create_identifier(session, kind="email", value="jd@example.com")
    with pytest.raises(DuplicateError):
        create_identifier(session, kind="email", value="JD@example.com")
    found = find_or_create_identifier(session, "email", " Jd@Example.com")
    assert found.uuid == first["uuid"]
    # Same value, different kind is a different identifier
    create_identifier(session, kind="username", value="jd@example.com")


def test_identifier_requires_kind_and_value(session):
    with pytest.raises(MissingFieldError):
        create_identifier(session, kind="email")
    identifier = create_identifier(session, kind="email", value="a@b.c")
    with pytest.raises(MissingFieldError):
        update_identifier(session, identifier["uuid"], value=None)


def test_identifier_update_renormalizes(session):
    identifier = create_identifier(session, kind="email", value="a@b.c")
    updated = update_identifier(session, identifier["uuid"], value="NEW@B.C")
    assert (updated["value"], updated["name"]) == ("new@b.c", "new@b.c")
    named = update_identifier(session, identifier["uuid"], name="work email")
    renamed = update_identifier(session, named["uuid"], value="x@b.c")
    assert renamed["name"] == "work email"  # a custom name is kept


def test_request_identifiers_filters(session):
    create_identifier(session, kind="email", value="jd@example.com")
    create_identifier(session, kind="username", value="jd")
    assert len(request_identifiers(session, q="jd")) == 2
    assert [i["kind"] for i in request_identifiers(session, kind="EMAIL")] == ["email"]


def test_relationship_crud(session):
    person = create_person(session, name="jd")
    org = create_organization(session, name="acme")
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


def test_request_relationships_filters(session):
    a = create_person(session, name="a")
    b = create_person(session, name="b")
    home = create_place(session, name="home")
    create_relationship(session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows")
    create_relationship(
        session, from_uuid=b["uuid"], to_uuid=home["uuid"], kind="lives_at"
    )
    assert len(request_relationships(session, element_uuid=b["uuid"])) == 2
    assert len(request_relationships(session, element_uuid=a["uuid"])) == 1
    assert [r["kind"] for r in request_relationships(session, kind="Lives at")] == [
        "lives_at"
    ]


def test_deleting_an_end_deletes_the_relationship(session):
    a = create_person(session, name="a")
    b = create_person(session, name="b")
    rel = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows"
    )
    delete_person(session, b["uuid"])
    with pytest.raises(NotFoundError):
        request_relationship(session, rel["uuid"])


def test_sources(session):
    person = create_person(session, name="jd")
    shot = create_datafile(session, name="shot.png")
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

    updated = update_source(session, source["id"], confidence=0.3, datafile_uuid=None)
    assert (updated["confidence"], updated["datafile_uuid"]) == (0.3, None)
    assert updated["url"] == "https://example.com/jd"

    delete_source(session, source["id"])
    assert request_sources(session, person["uuid"]) == []


def test_sources_on_relationships(session):
    a = create_person(session, name="a")
    b = create_person(session, name="b")
    rel = create_relationship(
        session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows"
    )
    create_source(session, rel["uuid"], url="https://example.com/photo")
    assert len(request_sources(session, rel["uuid"])) == 1


def test_projects(session):
    a = create_person(session, name="a")
    b = create_person(session, name="b")
    case1 = create_project(session, name="case 1", element_uuids=[a["uuid"]])
    case2 = create_project(session, name="case 2")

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

    delete_project(session, case1["uuid"])
    assert len(request_elements(session, type="person")) == 2  # members are kept


def test_search(session):
    jane = create_person(session, name="Jane")
    create_person(session, name="Janet")
    acme = create_organization(session, name="Jane's Bakery")
    email = create_identifier(session, kind="email", value="jane@example.com")
    create_relationship(
        session, from_uuid=jane["uuid"], to_uuid=email["uuid"], kind="uses"
    )
    github = create_platform(session, name="GitHub")
    account = create_account(
        session,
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

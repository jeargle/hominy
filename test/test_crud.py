"""The Python CRUD layer, used directly as a server-side script would."""

import uuid

import pytest
from pydantic import ValidationError

from hominy.datafile.api import create_datafile, link_element, unlink_element
from hominy.main.api import (
    InvalidReferenceError,
    NotFoundError,
    create_note,
    delete_note,
    request_element,
    request_notes,
    update_note,
)
from hominy.organization.api import create_organization, request_organization
from hominy.person.api import (
    create_person,
    delete_person,
    request_people,
    request_person,
    update_person,
)
from hominy.place.api import create_place
from hominy.webpage.api import create_account, create_platform, request_account


def test_person_crud(session, project):
    person = create_person(
        session, project_uuids=[project], name="jd", fullname="Jane Doe"
    )
    assert isinstance(person["uuid"], uuid.UUID)
    assert person["fullname"] == "Jane Doe"
    assert person["type"] == "person"

    assert request_person(session, person["uuid"]) == person
    assert request_person(session, str(person["uuid"])) == person  # str UUIDs work

    updated = update_person(session, person["uuid"], sex="f")
    assert updated["sex"] == "f"
    assert updated["fullname"] == "Jane Doe"

    delete_person(session, person["uuid"])
    with pytest.raises(NotFoundError):
        request_person(session, person["uuid"])


def test_request_many(session, project):
    for name in ["alice", "bob", "alicia"]:
        create_person(session, project_uuids=[project], name=name)
    assert [p["name"] for p in request_people(session, q="ali")] == ["alice", "alicia"]
    assert [p["name"] for p in request_people(session, limit=1, offset=1)] == ["bob"]


def test_unknown_field_raises(session, project):
    with pytest.raises(ValidationError):
        create_person(session, project_uuids=[project], name="x", bogus=1)


def test_references(session, project):
    home = create_place(session, project_uuids=[project], name="home", city="Austin")
    org = create_organization(session, project_uuids=[project], name="reddit")
    site = create_platform(
        session,
        project_uuids=[project],
        name="reddit",
        url="https://www.reddit.com",
        organization_uuid=org["uuid"],
    )
    person = create_person(session, project_uuids=[project], name="jd")
    account = create_account(
        session,
        project_uuids=[project],
        username="jd_reddit",
        person_uuid=person["uuid"],
        organization_uuid=org["uuid"],
        platform_uuid=site["uuid"],
    )

    assert request_organization(session, org["uuid"])["account_uuids"] == [
        account["uuid"]
    ]
    assert request_account(session, account["uuid"])["person_uuid"] == person["uuid"]

    with pytest.raises(InvalidReferenceError):
        create_account(
            session, project_uuids=[project], person_uuid=home["uuid"]
        )  # a Place, not a Person


def test_notes(session, project):
    person = create_person(session, project_uuids=[project], name="jd")
    note = create_note(session, person["uuid"], "first")
    create_note(session, person["uuid"], "second")
    assert note["element_uuid"] == person["uuid"]

    update_note(session, note["id"], "edited")
    delete_note(session, note["id"] + 1)
    assert [n["text"] for n in request_notes(session, person["uuid"])] == ["edited"]


def test_request_element(session, project):
    org = create_organization(session, project_uuids=[project], name="acme")
    assert request_element(session, org["uuid"])["type"] == "organization"


def test_datafile_links(session, project):
    datafile = create_datafile(session, project_uuids=[project], name="shot.png")
    person = create_person(session, project_uuids=[project], name="jd")
    linked = link_element(session, datafile["uuid"], person["uuid"])
    assert linked["element_uuids"] == [person["uuid"]]
    assert (
        unlink_element(session, datafile["uuid"], person["uuid"])["element_uuids"] == []
    )

"""Identifiers, accounts and data files as metadata of an element (#90)."""

import pytest

from hominy.datafile.api import create_datafile, link_element
from hominy.identifier.api import create_identifier
from hominy.main.metadata import request_metadata
from hominy.person.api import create_person
from hominy.relationship.api import create_relationship
from hominy.unknown.api import create_unknown
from hominy.webpage.api import create_account, create_platform


@pytest.fixture
def m(session, project):
    def make(fn, **values):
        return fn(session, project_uuids=[project], **values)

    p = {}
    p["ann"] = make(create_person, name="Ann")
    p["bob"] = make(create_person, name="Bob")
    p["reddit"] = make(create_platform, name="Reddit")
    p["account"] = make(
        create_account,
        username="ann",
        person_uuid=p["ann"]["uuid"],
        platform_uuid=p["reddit"]["uuid"],
    )
    p["forum"] = make(create_unknown, description="some forum")
    p["puppet"] = make(
        create_account, username="puppet", unknown_platform_uuid=p["forum"]["uuid"]
    )
    p["email"] = make(create_identifier, kind="email", value="ann@example.com")
    p["bob_email"] = make(create_identifier, kind="email", value="ann@example.com")
    p["phone"] = make(create_identifier, kind="phone", value="+14125550100")
    p["file"] = make(create_datafile, name="notes.txt", path="/tmp/notes.txt")
    link_element(session, p["file"]["uuid"], p["ann"]["uuid"])

    def rel(a, kind, b):
        return create_relationship(
            session, from_uuid=p[a]["uuid"], to_uuid=p[b]["uuid"], kind=kind
        )

    p["uses_email"] = rel("ann", "uses", "email")
    p["bob_uses"] = rel("bob", "uses", "bob_email")
    p["owns_phone"] = rel("ann", "owns", "phone")
    p["uses_puppet"] = rel("ann", "uses", "puppet")
    return p


def test_request_metadata(session, m):
    meta = request_metadata(session, m["ann"]["uuid"])
    ids = {i["value"]: i for i in meta["identifiers"]}
    assert ids["ann@example.com"]["relationship_kind"] == "uses"
    assert ids["ann@example.com"]["same_value"] == 1  # Bob's copy
    assert ids["+14125550100"]["relationship_kind"] == "owns"
    assert ids["+14125550100"]["same_value"] == 0
    accounts = {a["username"]: a for a in meta["accounts"]}
    assert accounts["ann"]["via"] == "owner"
    assert accounts["ann"]["platform"]["uuid"] == m["reddit"]["uuid"]
    assert accounts["puppet"]["via"] == "uses"
    assert accounts["puppet"]["platform"]["type"] == "unknown"
    assert accounts["puppet"]["relationship_uuid"] == m["uses_puppet"]["uuid"]
    assert [d["name"] for d in meta["datafiles"]] == ["notes.txt"]


def test_same_value_counts_only_in_the_project(session, m, project):
    from hominy.project.api import create_project

    other = create_project(session, name="other case")
    meta = request_metadata(session, m["ann"]["uuid"], other["uuid"])
    assert meta["identifiers"][0]["same_value"] == 0


def test_empty_metadata(session, m):
    meta = request_metadata(session, m["reddit"]["uuid"])
    assert meta == {"identifiers": [], "accounts": [], "datafiles": []}


def test_metadata_api(client, m):
    body = client.get(f"/api/elements/{m['ann']['uuid']}/metadata").json()
    assert len(body["identifiers"]) == 2 and len(body["accounts"]) == 2
    assert (
        client.get(
            "/api/elements/00000000-0000-0000-0000-000000000000/metadata"
        ).status_code
        == 404
    )


def test_detail_page_section(client, m, project):
    page = client.get(f"/projects/{project}/people/{m['ann']['uuid']}").text
    assert "Identifiers and accounts" in page
    assert "ann@example.com" in page
    assert "1 other has this value" in page
    assert f"/projects/{project}/identifiers/{m['email']['uuid']}#same-value" in page
    assert "platform not known" not in page  # the puppet's is an unknown
    assert "notes.txt" in page
    assert 'id="datafiles"' in page
    bob = client.get(f"/projects/{project}/people/{m['bob']['uuid']}").text
    assert 'id="datafiles"' not in bob
    identifier = client.get(f"/projects/{project}/identifiers/{m['email']['uuid']}")
    assert "Identifiers and accounts" not in identifier.text

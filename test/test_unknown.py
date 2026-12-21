"""Unknown placeholder elements (#88)."""

from pathlib import Path

import pytest
from sqlalchemy import select

from hominy.importer.api import import_maigret
from hominy.main.api import InvalidValueError, link_rows, request_element
from hominy.main.merge import merge_elements
from hominy.main.models import Element
from hominy.organization.api import create_organization
from hominy.person.api import create_person, request_person
from hominy.place.api import create_place
from hominy.project.api import create_graph_view
from hominy.relationship.api import create_relationship, request_relationships
from hominy.unknown.api import (
    convert_unknown,
    create_unknown,
    fill_account_gaps,
    request_unknown,
    request_unknowns,
)
from hominy.webpage.api import (
    create_account,
    create_platform,
    request_account,
    update_account,
)

DATA = Path(__file__).parent / "data"


def _unknown(session, project, **values):
    return create_unknown(session, project_uuids=[project], **values)


def test_crud(session, project):
    u = _unknown(session, project, description="the man in the photo")
    assert u["type"] == "unknown" and u["name"] is None
    assert request_unknown(session, u["uuid"])["description"] == "the man in the photo"
    assert [x["uuid"] for x in request_unknowns(session, project_uuid=project)] == [
        u["uuid"]
    ]


def test_unknown_goes_where_entities_go(session, project):
    """Kinds that take any entity type take an Unknown too; kinds that take
    only identifiers or accounts don't."""
    jd = create_person(session, name="JD", project_uuids=[project])
    father = _unknown(session, project)
    create_relationship(
        session, from_uuid=father["uuid"], to_uuid=jd["uuid"], kind="parent_of"
    )
    other = _unknown(session, project)
    create_relationship(
        session, from_uuid=father["uuid"], to_uuid=other["uuid"], kind="married_to"
    )
    email = create_identifier_for(session, project)
    with pytest.raises(InvalidValueError):
        # "uses" goes from a person or organization *to* an identifier
        create_relationship(
            session, from_uuid=email, to_uuid=father["uuid"], kind="uses"
        )


def create_identifier_for(session, project):
    from hominy.identifier.api import create_identifier

    return create_identifier(
        session, kind="email", value="a@example.com", project_uuids=[project]
    )["uuid"]


def test_account_owner_and_platform(session, project):
    owner = _unknown(session, project)
    site = _unknown(session, project)
    account = create_account(
        session,
        username="ghost",
        unknown_owner_uuid=owner["uuid"],
        unknown_platform_uuid=site["uuid"],
        project_uuids=[project],
    )
    assert account["unknown_owner_uuid"] == owner["uuid"]
    assert account["unknown_platform_uuid"] == site["uuid"]

    def id_of(element):
        return session.scalar(select(Element.id).where(Element.uuid == element["uuid"]))

    rows = {row[:3] for row in link_rows(session)}
    assert (id_of(owner), id_of(account), "has_account") in rows
    assert (id_of(account), id_of(site), "on") in rows


def test_unknown_owner_excludes_known_owner(session, project):
    jd = create_person(session, name="JD", project_uuids=[project])
    owner = _unknown(session, project)
    with pytest.raises(InvalidValueError, match="not both"):
        create_account(
            session,
            name="x",
            person_uuid=jd["uuid"],
            unknown_owner_uuid=owner["uuid"],
            project_uuids=[project],
        )
    reddit = create_platform(session, name="Reddit", project_uuids=[project])
    with pytest.raises(InvalidValueError, match="not both"):
        create_account(
            session,
            name="x",
            platform_uuid=reddit["uuid"],
            unknown_platform_uuid=owner["uuid"],
            project_uuids=[project],
        )


def test_convert_keeps_identity_and_links(session, project):
    jd = create_person(session, name="JD", project_uuids=[project])
    father = _unknown(session, project, description="JD's father")
    rel = create_relationship(
        session, from_uuid=father["uuid"], to_uuid=jd["uuid"], kind="parent_of"
    )
    from hominy.main.api import create_note

    create_note(session, father["uuid"], "Named in the 1950 census?")
    create_graph_view(
        session,
        project,
        name="family",
        center_uuid=father["uuid"],
        nodes=[{"uuid": str(father["uuid"]), "x": 0, "y": 0, "fixed": True}],
    )

    person = convert_unknown(
        session, father["uuid"], "person", {"name": "Bob", "fullname": "Bob Doe"}
    )
    assert person["uuid"] == father["uuid"]
    assert person["type"] == "person"
    assert person["fullname"] == "Bob Doe"
    assert person["description"] == "JD's father"
    assert request_person(session, father["uuid"])["name"] == "Bob"
    assert request_element(session, father["uuid"])["type"] == "person"
    assert [r["uuid"] for r in request_relationships(session, kind="parent_of")] == [
        rel["uuid"]
    ]
    from hominy.main.api import request_notes

    assert [n["text"] for n in request_notes(session, father["uuid"])] == [
        "Named in the 1950 census?"
    ]
    from hominy.project.api import request_graph_views

    assert request_graph_views(session, project)[0]["center_uuid"] == father["uuid"]
    assert request_unknowns(session) == []


def test_convert_refused_when_links_disagree(session, project):
    jd = create_person(session, name="JD", project_uuids=[project])
    father = _unknown(session, project)
    create_relationship(
        session, from_uuid=father["uuid"], to_uuid=jd["uuid"], kind="parent_of"
    )
    with pytest.raises(InvalidValueError, match="parent_of"):
        convert_unknown(session, father["uuid"], "place")
    assert request_unknown(session, father["uuid"])["type"] == "unknown"
    with pytest.raises(InvalidValueError):
        convert_unknown(session, father["uuid"], "identifier")


def test_convert_account_owner(session, project):
    owner = _unknown(session, project)
    account = create_account(
        session,
        username="ghost",
        unknown_owner_uuid=owner["uuid"],
        project_uuids=[project],
    )
    with pytest.raises(InvalidValueError, match="person or an organization"):
        convert_unknown(session, owner["uuid"], "place")
    convert_unknown(session, owner["uuid"], "organization", {"name": "Ghost Inc"})
    after = request_account(session, account["uuid"])
    assert after["organization_uuid"] == owner["uuid"]
    assert after["unknown_owner_uuid"] is None


def test_convert_account_platform(session, project):
    site = _unknown(session, project)
    account = create_account(
        session,
        username="ghost",
        unknown_platform_uuid=site["uuid"],
        project_uuids=[project],
    )
    with pytest.raises(InvalidValueError, match="platform"):
        convert_unknown(session, site["uuid"], "person")
    convert_unknown(session, site["uuid"], "platform", {"name": "Mastodon"})
    after = request_account(session, account["uuid"])
    assert after["platform_uuid"] == site["uuid"]
    assert after["unknown_platform_uuid"] is None


def test_merge_unknown_into_known(session, project):
    jd = create_person(session, name="JD", project_uuids=[project])
    acme = create_organization(session, name="Acme", project_uuids=[project])
    boss = _unknown(session, project, description="JD's boss")
    create_relationship(
        session, from_uuid=jd["uuid"], to_uuid=boss["uuid"], kind="works_for"
    )
    account = create_account(
        session,
        username="theboss",
        unknown_owner_uuid=boss["uuid"],
        project_uuids=[project],
    )
    sue = create_person(session, name="Sue", project_uuids=[project])
    create_relationship(
        session, from_uuid=sue["uuid"], to_uuid=acme["uuid"], kind="works_for"
    )

    kept = merge_elements(session, sue["uuid"], boss["uuid"])
    assert kept["uuid"] == sue["uuid"]
    assert request_account(session, account["uuid"])["person_uuid"] == sue["uuid"]
    works = {
        (r["from_uuid"], r["to_uuid"])
        for r in request_relationships(session, kind="works_for")
    }
    assert works == {(jd["uuid"], sue["uuid"]), (sue["uuid"], acme["uuid"])}
    assert request_unknowns(session) == []
    assert request_person(session, sue["uuid"])["description"] == "JD's boss"


def test_merge_known_into_unknown_keeps_the_unknown_uuid(session, project):
    place = create_place(
        session, name="Diner", city="Pittsburgh", project_uuids=[project]
    )
    spot = _unknown(session, project, name="the meeting spot")
    kept = merge_elements(session, spot["uuid"], place["uuid"])
    assert kept["uuid"] == spot["uuid"] and kept["type"] == "place"


def test_import_without_person_makes_one_unknown_owner(session, project):
    report = (DATA / "maigret_simple.json").read_text()
    first = import_maigret(session, report, project_uuid=project)
    assert len(first["unknown_uuids"]) == 1
    owner = first["unknown_uuids"][0]
    for uuid in first["account_uuids"]:
        assert request_account(session, uuid)["unknown_owner_uuid"] == owner
    again = import_maigret(session, report, project_uuid=project)
    assert again["unknown_uuids"] == [owner]
    assert len(request_unknowns(session)) == 1


def test_import_for_person_replaces_bare_unknown(session, project):
    report = (DATA / "maigret_simple.json").read_text()
    first = import_maigret(session, report, project_uuid=project)
    jd = create_person(session, name="JD", project_uuids=[project])
    import_maigret(session, report, project_uuid=project, person_uuid=jd["uuid"])
    for uuid in first["account_uuids"]:
        account = request_account(session, uuid)
        assert account["person_uuid"] == jd["uuid"]
        assert account["unknown_owner_uuid"] is None
    assert request_unknowns(session) == []


def test_import_for_person_keeps_unknown_with_notes(session, project):
    from hominy.main.api import create_note

    report = (DATA / "maigret_simple.json").read_text()
    first = import_maigret(session, report, project_uuid=project)
    create_note(session, first["unknown_uuids"][0], "Probably a sock puppet")
    jd = create_person(session, name="JD", project_uuids=[project])
    import_maigret(session, report, project_uuid=project, person_uuid=jd["uuid"])
    assert len(request_unknowns(session)) == 1


def test_fill_account_gaps(session, project):
    reddit = create_platform(session, name="Reddit", project_uuids=[project])
    a = create_account(
        session, username="ghost", platform_uuid=reddit["uuid"], project_uuids=[project]
    )
    b = create_account(
        session,
        name="ghost too",
        identifier_uuid=a["identifier_uuid"],
        project_uuids=[project],
    )
    jd = create_person(session, name="JD", project_uuids=[project])
    owned = create_account(
        session,
        username="jd",
        person_uuid=jd["uuid"],
        platform_uuid=reddit["uuid"],
        project_uuids=[project],
    )
    assert fill_account_gaps(session, dry_run=True) == {
        "owners": 1,
        "platforms": 1,
        "accounts": 2,
    }
    assert request_unknowns(session) == []
    fill_account_gaps(session, project)
    a, b, owned = (request_account(session, x["uuid"]) for x in (a, b, owned))
    assert a["unknown_owner_uuid"] == b["unknown_owner_uuid"] is not None
    assert b["unknown_platform_uuid"] is not None
    assert a["unknown_platform_uuid"] is None
    assert owned["unknown_owner_uuid"] is None
    assert len(request_unknowns(session)) == 2
    assert fill_account_gaps(session) == {"owners": 0, "platforms": 0, "accounts": 0}


def test_update_account_to_known_owner(session, project):
    owner = _unknown(session, project)
    account = create_account(
        session,
        username="ghost",
        unknown_owner_uuid=owner["uuid"],
        project_uuids=[project],
    )
    jd = create_person(session, name="JD", project_uuids=[project])
    updated = update_account(
        session, account["uuid"], person_uuid=jd["uuid"], unknown_owner_uuid=None
    )
    assert updated["person_uuid"] == jd["uuid"]


def test_ui_resolve(client, session, project):
    jd = create_person(session, name="JD", project_uuids=[project])
    father = _unknown(session, project, description="JD's father")
    create_relationship(
        session, from_uuid=father["uuid"], to_uuid=jd["uuid"], kind="parent_of"
    )
    page = client.get(f"/projects/{project}/unknowns/{father['uuid']}")
    assert page.status_code == 200
    assert "<h1>?</h1>" in page.text
    assert "Resolve" in page.text
    assert 'value="place" disabled' in page.text  # parent_of needs a person

    response = client.post(
        f"/projects/{project}/unknowns/{father['uuid']}/convert",
        data={"type": "person"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/projects/{project}/people/{father['uuid']}/edit"
    )
    assert request_person(session, father["uuid"])["description"] == "JD's father"


def test_ui_merge(client, session, project):
    sue = create_person(session, name="Sue", project_uuids=[project])
    boss = _unknown(session, project)
    response = client.post(
        f"/projects/{project}/unknowns/{boss['uuid']}/merge",
        data={"keep_uuid": str(sue["uuid"])},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/projects/{project}/people/{sue['uuid']}"
    assert request_unknowns(session) == []

    other = _unknown(session, project)
    response = client.post(
        f"/projects/{project}/unknowns/{other['uuid']}/merge", data={}
    )
    assert response.status_code == 422
    assert "Choose the element" in response.text


def test_ui_picker_only_types(client, session, project):
    create_person(session, name="Annex person", project_uuids=[project])
    create_platform(session, name="Annex platform", project_uuids=[project])
    from hominy.identifier.api import create_identifier

    create_identifier(session, kind="username", value="annex", project_uuids=[project])
    html = client.get(
        "/pick", params={"field": "keep_uuid", "q": "annex", "types": "person,platform"}
    ).text
    assert "Annex person" in html and "Annex platform" in html
    assert "type-identifier" not in html


def test_api_convert(client, session, project):
    u = _unknown(session, project)
    response = client.post(
        f"/api/unknowns/{u['uuid']}/convert",
        json={"type": "organization", "values": {"name": "Acme"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["type"] == "organization"
    assert client.get(f"/api/organizations/{u['uuid']}").json()["name"] == "Acme"
    bad = client.post(f"/api/unknowns/{u['uuid']}/convert", json={"type": "person"})
    assert bad.status_code == 404  # no longer an unknown

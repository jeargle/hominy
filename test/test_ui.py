"""The server-rendered web UI, through FastAPI's TestClient."""

import re
from datetime import date

import pytest

from hominy.datafile.api import create_datafile, request_datafile
from hominy.identifier.api import create_identifier
from hominy.main.api import (
    count_elements,
    create_note,
    request_element,
    request_elements_by_uuid,
    request_graph,
    request_notes,
    request_sources,
)
from hominy.organization.api import create_organization
from hominy.person.api import create_person, request_people, request_person
from hominy.project.api import add_to_project, create_project, request_project
from hominy.relationship.api import (
    create_relationship,
    request_relationship_kinds,
    request_relationships,
)
from hominy.ui.types import TYPES
from hominy.webpage.api import create_account, create_platform, request_account

HX = {"HX-Request": "true"}


@pytest.fixture
def sample(session):
    """A person with an account, an email, an employer and a project."""
    jd = create_person(session, name="jd", fullname="Jane Doe")
    acme = create_organization(session, name="acme")
    github = create_platform(
        session, name="GitHub", profile_url="https://github.com/{}"
    )
    account = create_account(
        session, username="jdoe", platform_uuid=github["uuid"], person_uuid=jd["uuid"]
    )
    email = create_identifier(session, kind="email", value="jd@example.com")
    uses = create_relationship(
        session, from_uuid=jd["uuid"], to_uuid=email["uuid"], kind="uses"
    )
    works = create_relationship(
        session,
        from_uuid=jd["uuid"],
        to_uuid=acme["uuid"],
        kind="works_for",
        start_date=date(2020, 1, 1),
    )
    case = create_project(session, name="case 1")
    add_to_project(session, case["uuid"], jd["uuid"])
    return {
        "jd": jd,
        "acme": acme,
        "github": github,
        "account": account,
        "email": email,
        "uses": uses,
        "works": works,
        "case": case,
    }


#
# CRUD helpers added for the UI
#


def test_request_graph(session, sample):
    jd = sample["jd"]["uuid"]
    graph = request_graph(session, jd)
    nodes = {n["uuid"]: n for n in graph["nodes"]}
    assert graph["center"] == jd
    assert nodes[jd]["depth"] == 0
    assert set(nodes) == {
        jd,
        sample["acme"]["uuid"],
        sample["email"]["uuid"],
        sample["account"]["uuid"],
        sample["case"]["uuid"],
    }
    edges = {(e["source"], e["kind"], e["target"]): e for e in graph["edges"]}
    assert (
        edges[(jd, "uses", sample["email"]["uuid"])]["uuid"] == sample["uses"]["uuid"]
    )
    assert edges[(jd, "has_account", sample["account"]["uuid"])]["uuid"] is None
    assert (sample["case"]["uuid"], "includes", jd) in edges
    assert not graph["truncated"]

    # Two steps out reaches the account's platform and username.
    deeper = {
        n["uuid"]: n["depth"] for n in request_graph(session, jd, depth=2)["nodes"]
    }
    assert deeper[sample["github"]["uuid"]] == 2
    assert deeper[sample["account"]["uuid"]] == 1


def test_request_graph_limits(session, sample):
    graph = request_graph(session, sample["jd"]["uuid"], max_nodes=2)
    assert len(graph["nodes"]) == 2
    assert graph["truncated"]
    assert request_graph(session, sample["jd"]["uuid"], depth=0)["nodes"] == [
        {"uuid": sample["jd"]["uuid"], "type": "person", "name": "jd", "depth": 0}
    ]
    # A relationship is centered on its "from" element.
    assert (
        request_graph(session, sample["works"]["uuid"])["center"]
        == (sample["jd"]["uuid"])
    )


def test_ui_helpers(session, sample):
    counts = count_elements(session)
    assert counts["person"] == 1 and counts["relationship"] == 2
    found = request_elements_by_uuid(
        session, [sample["jd"]["uuid"], str(sample["acme"]["uuid"]), None]
    )
    assert {e["name"] for e in found.values()} == {"jd", "acme"}
    assert request_relationship_kinds(session) == ["uses", "works_for"]


def test_graph_api(client, session, sample):
    url = f"/api/elements/{sample['jd']['uuid']}/graph?depth=2"
    body = client.get(url).json()
    assert body["center"] == str(sample["jd"]["uuid"])
    assert len(body["nodes"]) == 7
    assert (
        client.get(
            "/api/elements/00000000-0000-0000-0000-000000000000/graph"
        ).status_code
        == 404
    )


#
# Pages
#


def test_home(client, sample):
    page = client.get("/")
    assert page.status_code == 200
    assert "case 1" in page.text
    for t in TYPES:
        assert f'href="/{t.plural}"' in page.text
    assert '<script src="/static/vendor/htmx-2.0.11.min.js">' in page.text


def test_static_files(client):
    for path in [
        "/static/hominy.css",
        "/static/graph.js",
        "/static/vendor/htmx-2.0.11.min.js",
        "/static/vendor/d3-7.9.2.min.js",
    ]:
        assert client.get(path).status_code == 200, path


@pytest.mark.parametrize("t", TYPES, ids=lambda t: t.plural)
def test_library_pages(client, sample, t):
    page = client.get(f"/{t.plural}")
    assert page.status_code == 200
    assert t.label_plural in page.text


def test_library_shows_and_filters(client, session, sample):
    create_person(session, name="bob")
    page = client.get("/people")
    assert ">jd<" in page.text and ">bob<" in page.text
    assert "Jane Doe" in page.text

    rows = client.get("/people?q=bo", headers={**HX, "HX-Target": "rows"})
    assert "<html" not in rows.text  # just the table
    assert ">bob<" in rows.text and ">jd<" not in rows.text

    # Referenced elements are shown by name.
    accounts = client.get("/accounts").text
    assert ">GitHub<" in accounts and ">jd<" in accounts

    identifiers = client.get("/identifiers?kind=email").text
    assert "jd@example.com" in identifiers and "jdoe" not in identifiers


def test_library_pages_through(client, session):
    for i in range(55):
        create_person(session, name=f"p{i:02d}")
    first = client.get("/people").text
    assert ">p49<" in first and ">p50<" not in first
    assert "offset=50" in first
    second = client.get("/people?offset=50").text
    assert ">p50<" in second and ">p54<" in second and ">p00<" not in second


@pytest.mark.parametrize("t", TYPES, ids=lambda t: t.plural)
def test_detail_and_edit_pages(client, session, sample, t):
    uuid = (
        t.request_many(session, limit=1)[0]["uuid"]
        if t.request_many(session, limit=1)
        else t.create(session, name="x")["uuid"]
    )
    for path in [f"/{t.plural}/{uuid}", f"/{t.plural}/{uuid}/edit"]:
        page = client.get(path)
        assert page.status_code == 200, path
    assert client.get(f"/graph/{uuid}").status_code == 200


def test_person_detail(client, sample):
    page = client.get(f"/people/{sample['jd']['uuid']}").text
    assert "Jane Doe" in page
    assert "works_for" in page and ">acme<" in page  # relationship
    assert "jd@example.com" in page
    assert ">jdoe<" in page  # account
    assert ">case 1<" in page  # project


def test_not_found(client):
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get("/nothing").status_code == 404
    assert client.get(f"/people/{missing}").status_code == 404
    assert client.get(f"/graph/{missing}").status_code == 404


def test_wrong_type_is_not_found(client, sample):
    assert client.get(f"/places/{sample['jd']['uuid']}").status_code == 404


def test_element_redirect(client, sample):
    response = client.get(f"/elements/{sample['acme']['uuid']}", follow_redirects=False)
    assert response.headers["location"] == f"/organizations/{sample['acme']['uuid']}"


def test_search(client, sample):
    page = client.get("/search?q=jd").text
    assert ">jd<" in page and "jd@example.com" in page
    # Identifier matches also find the accounts' owners.
    partial = client.get("/search?q=jdoe", headers={**HX, "HX-Target": "results"})
    assert "<html" not in partial.text
    assert ">jd<" in partial.text and ">jdoe<" in partial.text
    graph_links = client.get("/search?q=acme&to=graph").text
    assert f"/graph/{sample['acme']['uuid']}" in graph_links


def test_pick(client, sample):
    page = client.get("/pick?field=to_uuid&q=ac").text
    assert f'name="to_uuid" value="{sample["acme"]["uuid"]}"' in page
    assert "works_for" not in page  # relationships aren't offered


#
# Forms
#


def test_create_person(client, session):
    response = client.post(
        "/people/new",
        data={"name": "bob", "fullname": "Bob Roe", "sex": "", "url": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    bob = request_people(session, q="bob")[0]
    assert response.headers["location"] == f"/people/{bob['uuid']}"
    assert bob["fullname"] == "Bob Roe"
    assert bob["sex"] is None


def test_create_with_htmx_redirects(client, session):
    response = client.post("/places/new", data={"name": "home"}, headers=HX)
    assert response.status_code == 204
    assert response.headers["HX-Redirect"].startswith("/places/")


def test_create_errors_rerender_form(client, session):
    response = client.post("/identifiers/new", data={"kind": "email", "value": ""})
    assert response.status_code == 200
    assert 'role="alert"' in response.text
    assert "needs value" in response.text

    response = client.post("/places/new", data={"name": "x", "latitude": "north"})
    assert 'role="alert"' in response.text
    assert 'value="north"' in response.text  # input kept


def test_create_account_with_username(client, session, sample):
    response = client.post(
        "/accounts/new",
        data={
            "username": "@jd2",
            "platform_uuid": str(sample["github"]["uuid"]),
            "person_uuid": str(sample["jd"]["uuid"]),
        },
        follow_redirects=False,
    )
    uuid = response.headers["location"].rsplit("/", 1)[1]
    account = request_account(session, uuid)
    assert account["name"] == "jd2"
    assert account["url"] == "https://github.com/jd2"


def test_edit(client, session, sample):
    url = f"/people/{sample['jd']['uuid']}/edit"
    form = client.get(url).text
    assert 'value="Jane Doe"' in form
    response = client.post(
        url, data={"name": "jd", "fullname": "", "sex": "f"}, follow_redirects=False
    )
    assert response.status_code == 303
    jd = request_person(session, sample["jd"]["uuid"])
    assert jd["fullname"] is None  # cleared
    assert jd["sex"] == "f"


def test_edit_account_prefills_username(client, sample):
    form = client.get(f"/accounts/{sample['account']['uuid']}/edit").text
    assert re.search(r'name="username" value="jdoe"', form)


def test_edit_relationship_error(client, sample):
    url = f"/relationships/{sample['works']['uuid']}/edit"
    response = client.post(
        url,
        data={
            "kind": "works_for",
            "start_date": "2021-01-01",
            "end_date": "2020-01-01",
        },
    )
    assert "end_date is before start_date" in response.text


def test_delete(client, session, sample):
    response = client.post(
        f"/organizations/{sample['acme']['uuid']}/delete", follow_redirects=False
    )
    assert response.headers["location"] == "/organizations"
    assert client.get(f"/organizations/{sample['acme']['uuid']}").status_code == 404


#
# "Add linked" dialog
#


def test_add_linked_dialog(client, session, sample):
    jd = sample["jd"]["uuid"]
    dialog = client.get(f"/people/new?link={jd}", headers=HX).text
    assert "<html" not in dialog
    assert f'name="link_uuid" value="{jd}"' in dialog
    assert 'value="knows"' in dialog

    response = client.post(
        "/people/new",
        data={
            "name": "bob",
            "link_uuid": str(jd),
            "link_kind": "sibling of",
            "link_direction": "from",
        },
        headers=HX,
    )
    assert response.headers["HX-Redirect"] == f"/people/{jd}"
    bob = request_people(session, q="bob")[0]
    rel = request_relationships(session, element_uuid=bob["uuid"])[0]
    assert (rel["from_uuid"], rel["kind"], rel["to_uuid"]) == (
        jd,
        "sibling_of",
        bob["uuid"],
    )


def test_add_linked_uses_direct_reference(client, session, sample):
    jd = sample["jd"]["uuid"]
    dialog = client.get(f"/accounts/new?link={jd}", headers=HX).text
    assert re.search(rf'<option value="{jd}" selected>', dialog)
    client.post(
        "/accounts/new",
        data={"username": "jd_x", "person_uuid": str(jd), "link_uuid": str(jd)},
        headers=HX,
    )
    accounts = request_person(session, jd)["account_uuids"]
    assert len(accounts) == 2
    assert len(request_relationships(session, element_uuid=jd)) == 2  # no new one


def test_add_linked_to_project(client, session, sample):
    case = sample["case"]["uuid"]
    response = client.post(
        "/places/new", data={"name": "office", "link_uuid": str(case)}, headers=HX
    )
    assert response.headers["HX-Redirect"] == f"/projects/{case}"
    assert len(request_project(session, case)["element_uuids"]) == 2


def test_add_linked_error_stays_in_dialog(client, sample):
    response = client.post(
        "/identifiers/new",
        data={"kind": "email", "link_uuid": str(sample["jd"]["uuid"])},
        headers=HX,
    )
    assert response.status_code == 200
    assert "<html" not in response.text
    assert 'role="alert"' in response.text


#
# Page sections
#


def test_notes_section(client, session, sample):
    jd = sample["jd"]["uuid"]
    section = client.post(f"/elements/{jd}/notes", data={"text": "hello"}, headers=HX)
    assert 'id="notes"' in section.text and "hello" in section.text
    assert "<html" not in section.text
    note = request_notes(session, jd)[0]

    empty = client.post(f"/elements/{jd}/notes", data={"text": " "}, headers=HX)
    assert 'role="alert"' in empty.text

    client.post(f"/elements/{jd}/notes/{note['id']}/delete", headers=HX)
    assert request_notes(session, jd) == []

    # Without HTMX the browser goes back to the page.
    response = client.post(
        f"/elements/{jd}/notes", data={"text": "plain"}, follow_redirects=False
    )
    assert response.headers["location"] == f"/people/{jd}"


def test_sources_section(client, session, sample):
    uses = sample["uses"]["uuid"]
    datafile = create_datafile(session, name="shot.png")
    section = client.post(
        f"/elements/{uses}/sources",
        data={
            "url": "https://forum.example.com/1",
            "retrieved_at": "2024-03-01T12:30",
            "confidence": "0.8",
            "datafile_uuid": str(datafile["uuid"]),
            "description": "",
        },
        headers=HX,
    ).text
    assert "https://forum.example.com/1" in section
    assert "2024-03-01 12:30 UTC" in section and "0.80" in section
    source = request_sources(session, uses)[0]
    assert source["datafile_uuid"] == datafile["uuid"]

    bad = client.post(f"/elements/{uses}/sources", data={"confidence": "3"}, headers=HX)
    assert 'role="alert"' in bad.text

    client.post(f"/elements/{uses}/sources/{source['id']}/delete", headers=HX)
    assert request_sources(session, uses) == []


def test_relationships_section(client, session, sample):
    jd, acme = sample["jd"]["uuid"], sample["acme"]["uuid"]
    section = client.post(
        f"/elements/{acme}/relationships",
        data={"direction": "to", "kind": "founded", "other_uuid": str(jd)},
        headers=HX,
    ).text
    assert "founded" in section
    rels = request_relationships(session, kind="founded")
    assert (rels[0]["from_uuid"], rels[0]["to_uuid"]) == (jd, acme)

    missing = client.post(
        f"/elements/{acme}/relationships", data={"kind": "x"}, headers=HX
    )
    assert "Choose the other element" in missing.text

    client.post(f"/elements/{acme}/relationships/{rels[0]['uuid']}/delete", headers=HX)
    assert request_relationships(session, kind="founded") == []


def test_projects_section(client, session, sample):
    acme, case = sample["acme"]["uuid"], sample["case"]["uuid"]
    section = client.post(
        f"/elements/{acme}/projects", data={"project_uuid": str(case)}, headers=HX
    ).text
    assert "case 1" in section
    assert request_element(session, acme)["project_uuids"] == [case]
    client.post(f"/elements/{acme}/projects/{case}/delete", headers=HX)
    assert request_element(session, acme)["project_uuids"] == []


def test_project_members(client, session, sample):
    case = sample["case"]["uuid"]
    page = client.get(f"/projects/{case}").text
    assert "Members" in page and ">jd<" in page

    acme = sample["acme"]["uuid"]
    client.post(
        f"/projects/{case}/members", data={"member_uuid": str(acme)}, headers=HX
    )
    assert acme in request_project(session, case)["element_uuids"]
    client.post(f"/projects/{case}/members/{acme}/delete", headers=HX)
    assert acme not in request_project(session, case)["element_uuids"]


def test_datafile_links(client, session, sample):
    datafile = create_datafile(session, name="shot.png")["uuid"]
    jd = sample["jd"]["uuid"]
    client.post(
        f"/datafiles/{datafile}/members", data={"member_uuid": str(jd)}, headers=HX
    )
    assert request_datafile(session, datafile)["element_uuids"] == [jd]
    assert "Linked elements" in client.get(f"/datafiles/{datafile}").text
    client.post(f"/datafiles/{datafile}/members/{jd}/delete", headers=HX)
    assert request_datafile(session, datafile)["element_uuids"] == []


def test_members_only_for_projects_and_datafiles(client, sample):
    response = client.post(
        f"/people/{sample['jd']['uuid']}/members", data={"member_uuid": "x"}
    )
    assert response.status_code == 404


def test_notes_shown_escaped(client, session, sample):
    create_note(session, sample["jd"]["uuid"], "<script>alert(1)</script>")
    page = client.get(f"/people/{sample['jd']['uuid']}").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_form_fields_are_unique(client):
    for t in TYPES:
        form = client.get(f"/{t.plural}/new").text
        names = re.findall(r'<(?:input|select|textarea)[^>]* name="([^"]+)"', form)
        names = [n for n in names if n != "q"]  # picker search boxes
        assert len(names) == len(set(names)), (t.plural, names)

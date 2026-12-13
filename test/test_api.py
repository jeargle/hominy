import uuid

import pytest


def default_project(client):
    """A project for elements created in a test (every element needs one)."""
    if not hasattr(client, "hominy_project"):
        response = client.post("/api/projects", json={"name": "test project"})
        assert response.status_code == 201, response.text
        client.hominy_project = response.json()["uuid"]
    return client.hominy_project


def create(client, path, /, **body):
    if path not in ("projects", "relationships") and "project_uuids" not in body:
        body["project_uuids"] = [default_project(client)]
    response = client.post(f"/api/{path}", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    "path, body",
    [
        ("places", {"name": "home", "city": "Austin", "latitude": 30.27}),
        ("webpages", {"name": "github", "url": "https://github.com"}),
        ("organizations", {"name": "acme"}),
        ("people", {"name": "jd", "fullname": "Jane Doe"}),
        ("accounts", {"name": "jd123"}),
        ("platforms", {"name": "GitHub", "profile_url": "https://github.com/{}"}),
        ("identifiers", {"kind": "email", "value": "jd@example.com"}),
        ("projects", {"name": "case 1"}),
        ("datafiles", {"name": "shot.png", "path": "/tmp"}),
    ],
)
def test_crud_round_trip(client, path, body):
    created = create(client, path, **body)
    for key, value in body.items():
        assert created[key] == value
    item_url = f"/api/{path}/{created['uuid']}"

    assert client.get(item_url).json() == created
    assert [i["uuid"] for i in client.get(f"/api/{path}").json()] == [created["uuid"]]

    patched = client.patch(item_url, json={"description": "updated"}).json()
    assert patched["description"] == "updated"
    first = next(iter(body))
    assert patched[first] == created[first]  # untouched fields are kept

    assert client.delete(item_url).status_code == 204
    assert client.get(item_url).status_code == 404


def test_list_search_and_paging(client):
    for name in ["alice", "bob", "alicia"]:
        create(client, "people", name=name)
    names = [p["name"] for p in client.get("/api/people?q=ali").json()]
    assert names == ["alice", "alicia"]
    page = client.get("/api/people?limit=1&offset=1").json()
    assert [p["name"] for p in page] == ["bob"]


def test_list_is_filtered_by_type(client):
    create(client, "people", name="p")
    create(client, "places", name="x")
    assert len(client.get("/api/people").json()) == 1
    assert len(client.get("/api/places").json()) == 1


def test_unknown_field_rejected(client):
    response = client.post("/api/people", json={"name": "x", "bogus": 1})
    assert response.status_code == 422


def test_missing_item_404(client):
    assert client.get(f"/api/people/{uuid.uuid4()}").status_code == 404


def test_account_references(client):
    person = create(client, "people", name="jd")
    org = create(client, "organizations", name="reddit")
    site = create(
        client,
        "platforms",
        name="reddit",
        profile_url="https://www.reddit.com/user/{}",
        organization_uuid=org["uuid"],
    )
    account = create(
        client,
        "accounts",
        username="jd_reddit",
        person_uuid=person["uuid"],
        organization_uuid=org["uuid"],
        platform_uuid=site["uuid"],
    )
    assert account["person_uuid"] == person["uuid"]
    assert account["organization_uuid"] == org["uuid"]
    assert account["platform_uuid"] == site["uuid"]
    assert account["name"] == "jd_reddit"
    assert account["url"] == "https://www.reddit.com/user/jd_reddit"
    identifier = client.get(f"/api/identifiers/{account['identifier_uuid']}").json()
    assert (identifier["kind"], identifier["value"]) == ("username", "jd_reddit")
    assert identifier["account_uuids"] == [account["uuid"]]

    site = client.get(f"/api/platforms/{site['uuid']}").json()
    assert site["account_uuids"] == [account["uuid"]]
    org = client.get(f"/api/organizations/{org['uuid']}").json()
    assert org["platform_uuids"] == [site["uuid"]]

    person = client.get(f"/api/people/{person['uuid']}").json()
    assert person["account_uuids"] == [account["uuid"]]

    # Clearing a reference
    account = client.patch(
        f"/api/accounts/{account['uuid']}", json={"person_uuid": None}
    ).json()
    assert account["person_uuid"] is None


def test_reference_to_wrong_type_rejected(client):
    place = create(client, "places", name="x")
    response = client.post(
        "/api/accounts", json={"name": "a", "person_uuid": place["uuid"]}
    )
    assert response.status_code == 422
    response = client.post(
        "/api/accounts", json={"name": "a", "person_uuid": str(uuid.uuid4())}
    )
    assert response.status_code == 422


def test_notes(client):
    person = create(client, "people", name="jd")
    notes_url = f"/api/elements/{person['uuid']}/notes"

    note = client.post(notes_url, json={"text": "first"}).json()
    client.post(notes_url, json={"text": "second"})
    assert [n["text"] for n in client.get(notes_url).json()] == ["first", "second"]
    assert note["element_uuid"] == person["uuid"]

    updated = client.patch(f"/api/notes/{note['id']}", json={"text": "edited"})
    assert updated.json()["text"] == "edited"

    assert client.delete(f"/api/notes/{note['id']}").status_code == 204
    assert [n["text"] for n in client.get(notes_url).json()] == ["second"]

    # Deleting the element deletes its notes
    client.delete(f"/api/people/{person['uuid']}")
    assert client.get(notes_url).status_code == 404


def test_get_any_element(client):
    org = create(client, "organizations", name="acme")
    element = client.get(f"/api/elements/{org['uuid']}").json()
    assert element["type"] == "organization"
    assert element["name"] == "acme"


def test_datafile_links(client):
    datafile = create(client, "datafiles", name="shot.png")
    person = create(client, "people", name="jd")
    link_url = f"/api/datafiles/{datafile['uuid']}/elements/{person['uuid']}"

    linked = client.put(link_url).json()
    assert linked["element_uuids"] == [person["uuid"]]
    assert client.put(link_url).json()["element_uuids"] == [person["uuid"]]

    unlinked = client.delete(link_url).json()
    assert unlinked["element_uuids"] == []


def test_relationships(client):
    jd = create(client, "people", name="jd")
    home = create(client, "places", name="home")
    rel = create(
        client,
        "relationships",
        from_uuid=jd["uuid"],
        to_uuid=home["uuid"],
        kind="lives_at",
        start_date="2020-01-01",
    )
    assert rel["start_date"] == "2020-01-01"
    listed = client.get(f"/api/relationships?element={home['uuid']}").json()
    assert [r["uuid"] for r in listed] == [rel["uuid"]]
    assert client.get("/api/relationships?kind=knows").json() == []

    bad = client.patch(
        f"/api/relationships/{rel['uuid']}", json={"end_date": "2019-01-01"}
    )
    assert bad.status_code == 422
    missing = client.post("/api/relationships", json={"from_uuid": jd["uuid"]})
    assert missing.status_code == 422


def test_same_value_identifiers(client):
    first = create(client, "identifiers", kind="email", value="a@b.c")
    same = {"kind": "email", "value": "A@B.C"}
    second = client.post(
        "/api/identifiers", json={**same, "project_uuids": [default_project(client)]}
    )
    assert second.status_code == 201  # not shared by default
    second = second.json()
    assert second["uuid"] != first["uuid"] and second["value"] == "a@b.c"
    candidates = client.get(f"/api/identifiers/{first['uuid']}/same-value").json()
    assert [i["uuid"] for i in candidates] == [second["uuid"]]
    # Another project keeps its own copy, which isn't a candidate here.
    other = create(client, "projects", name="other")
    copy = create(client, "identifiers", **same, project_uuids=[other["uuid"]])
    assert copy["value"] == "a@b.c"
    candidates = client.get(f"/api/identifiers/{copy['uuid']}/same-value").json()
    assert candidates == []


def test_aliases(client):
    jd = create(client, "people", name="jd", fullname="Jane Doe")
    url = f"/api/elements/{jd['uuid']}/aliases"
    alias = client.post(url, json={"name": "Janie  D"})
    assert alias.status_code == 201, alias.text
    alias = alias.json()
    assert (alias["kind"], alias["value"]) == ("name", "Janie D")
    assert [a["uuid"] for a in client.get(url).json()] == [alias["uuid"]]
    names = client.get(f"/api/elements/{jd['uuid']}/names").json()
    assert names == ["jd", "Jane Doe", "Janie D"]
    assert client.delete(f"{url}/{alias['uuid']}").status_code == 204
    assert client.get(url).json() == []
    assert client.post(url, json={"name": " "}).status_code == 422
    place = create(client, "places", name="home")
    response = client.post(f"/api/elements/{place['uuid']}/aliases", json={"name": "x"})
    assert response.status_code == 422


def test_project_rules(client):
    jd = create(client, "people", name="jd")
    case = default_project(client)
    missing = client.post("/api/people", json={"name": "nobody"})
    assert missing.status_code == 422
    assert "isn't in any project" in missing.json()["detail"]

    other = create(client, "projects", name="other")
    outsider = create(client, "people", name="out", project_uuids=[other["uuid"]])
    link = client.post(
        "/api/relationships",
        json={"from_uuid": jd["uuid"], "to_uuid": outsider["uuid"], "kind": "knows"},
    )
    assert link.status_code == 422
    assert "share no project" in link.json()["detail"]
    account = client.post(
        "/api/accounts",
        json={"name": "x", "person_uuid": outsider["uuid"], "project_uuids": [case]},
    )
    assert account.status_code == 422

    # Can't leave an element in no project, or delete a non-empty project.
    assert (
        client.delete(f"/api/projects/{case}/elements/{jd['uuid']}").status_code == 422
    )
    assert client.delete(f"/api/projects/{case}").status_code == 422
    # Projects and relationships aren't members.
    assert (
        client.put(f"/api/projects/{case}/elements/{other['uuid']}").status_code == 422
    )
    assert client.get(f"/api/people/{jd['uuid']}").json()["project_uuids"] == [case]


def test_sources(client):
    jd = create(client, "people", name="jd")
    sources_url = f"/api/elements/{jd['uuid']}/sources"
    source = client.post(
        sources_url,
        json={
            "url": "https://example.com",
            "retrieved_at": "2026-12-01T10:00:00Z",
            "confidence": 0.9,
        },
    )
    assert source.status_code == 201, source.text
    source = source.json()
    assert client.get(sources_url).json() == [source]

    patched = client.patch(f"/api/sources/{source['id']}", json={"confidence": 0.2})
    assert patched.json()["confidence"] == 0.2
    patched = client.patch(
        f"/api/sources/{source['id']}",
        json={"quote": "jd lives in Austin", "method": "manual"},
    ).json()
    assert (patched["quote"], patched["method"]) == ("jd lives in Austin", "manual")
    assert client.post(sources_url, json={"confidence": 2}).status_code == 422
    assert client.delete(f"/api/sources/{source['id']}").status_code == 204
    assert client.get(f"/api/sources/{source['id']}").status_code == 404


def test_projects_and_search(client):
    jd = create(client, "people", name="jd")
    acme = create(client, "organizations", name="acme")
    case = create(client, "projects", name="case")
    member_url = f"/api/projects/{case['uuid']}/elements"
    client.put(f"{member_url}/{jd['uuid']}")
    client.put(f"{member_url}/{acme['uuid']}")
    client.delete(f"{member_url}/{acme['uuid']}")

    found = client.get(f"/api/elements?project={case['uuid']}").json()
    assert [e["uuid"] for e in found] == [jd["uuid"]]
    assert found[0]["project_uuids"] == [default_project(client), case["uuid"]]
    assert len(client.get("/api/elements?type=organization").json()) == 1
    assert len(client.get("/api/elements").json()) == 4  # with the 2 projects

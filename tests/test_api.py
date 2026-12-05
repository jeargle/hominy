import uuid

import pytest


def create(client, path, /, **body):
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
    assert patched["name"] == body["name"]  # untouched fields are kept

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
    site = create(client, "webpages", name="reddit")
    account = create(
        client,
        "accounts",
        name="jd_reddit",
        person_uuid=person["uuid"],
        organization_uuid=org["uuid"],
        webpage_uuid=site["uuid"],
    )
    assert account["person_uuid"] == person["uuid"]
    assert account["organization_uuid"] == org["uuid"]
    assert account["webpage_uuid"] == site["uuid"]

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


def test_places_on_people_and_organizations(client):
    home = create(client, "places", name="home")
    office = create(client, "places", name="office")
    person = create(client, "people", name="jd", place_uuids=[home["uuid"]])
    assert person["place_uuids"] == [home["uuid"]]

    org = create(
        client,
        "organizations",
        name="acme",
        place_uuids=[office["uuid"], home["uuid"]],
    )
    assert sorted(org["place_uuids"]) == sorted([office["uuid"], home["uuid"]])

    person = client.patch(
        f"/api/people/{person['uuid']}", json={"place_uuids": []}
    ).json()
    assert person["place_uuids"] == []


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


def test_index_redirects_to_docs(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"

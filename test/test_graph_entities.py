"""The graph of entities: accounts as edges, server-side filters (#39, #89)."""

import pytest

from hominy.datafile.api import create_datafile
from hominy.identifier.api import create_identifier
from hominy.main.api import request_graph
from hominy.organization.api import create_organization
from hominy.person.api import create_person
from hominy.project.api import create_graph_view, request_graph_view
from hominy.project.models import GraphView
from hominy.relationship.api import create_relationship, create_relationship_class
from hominy.unknown.api import create_unknown
from hominy.webpage.api import create_account, create_platform, create_webpage


@pytest.fixture
def g(session, project):
    """Ann works for Acme and is married to Bob; she is u/ann on Reddit
    (run by Reddit Inc, whose site is reddit.com), uses an email, and runs a
    sock puppet whose owner is unknown, on an unknown platform."""

    def make(fn, **values):
        return fn(session, project_uuids=[project], **values)

    p = {}
    p["ann"] = make(create_person, name="Ann")
    p["bob"] = make(create_person, name="Bob")
    p["site"] = make(create_webpage, name="reddit.com", url="https://reddit.com")
    p["inc"] = make(
        create_organization, name="Reddit Inc", webpage_uuid=p["site"]["uuid"]
    )
    p["acme"] = make(create_organization, name="Acme")
    p["reddit"] = make(
        create_platform, name="Reddit", organization_uuid=p["inc"]["uuid"]
    )
    p["account"] = make(
        create_account,
        username="ann",
        person_uuid=p["ann"]["uuid"],
        platform_uuid=p["reddit"]["uuid"],
    )
    p["who"] = make(create_unknown, description="puppet master")
    p["where"] = make(create_unknown, description="some forum")
    p["puppet"] = make(
        create_account,
        username="puppet",
        unknown_owner_uuid=p["who"]["uuid"],
        unknown_platform_uuid=p["where"]["uuid"],
    )
    p["email"] = make(create_identifier, kind="email", value="ann@example.com")
    p["file"] = make(create_datafile, name="notes.txt", path="/tmp/notes.txt")

    def rel(a, kind, b):
        return create_relationship(
            session, from_uuid=p[a]["uuid"], to_uuid=p[b]["uuid"], kind=kind
        )

    p["works"] = rel("ann", "works_for", "acme")
    p["married"] = rel("ann", "married_to", "bob")
    p["uses_email"] = rel("ann", "uses", "email")
    p["uses_puppet"] = rel("ann", "uses", "puppet")
    p["knows_puppet"] = rel("bob", "interacts_with", "puppet")
    return p


def edges_of(graph, g):
    names = {g[k]["uuid"]: k for k in g if "uuid" in g[k]}
    return {
        (names[e["source"]], e["kind"], names[e["target"]]): e for e in graph["edges"]
    }


def nodes_of(graph, g):
    names = {g[k]["uuid"]: k for k in g if "uuid" in g[k]}
    return {names[n["uuid"]]: n["depth"] for n in graph["nodes"]}


def test_one_step_from_a_person(session, g):
    graph = request_graph(session, g["ann"]["uuid"])
    assert nodes_of(graph, g) == {
        "ann": 0,
        "acme": 1,
        "bob": 1,
        "reddit": 1,  # her account
        "where": 1,  # "uses" the puppet account: to its (unknown) platform
    }
    edges = edges_of(graph, g)
    account = edges[("ann", "account", "reddit")]
    assert account["label"] == "ann"
    assert account["uuid"] == g["account"]["uuid"]
    assert account["element_type"] == "account"
    uses = edges[("ann", "uses", "where")]
    assert uses["label"] == "uses puppet"
    assert uses["uuid"] == g["uses_puppet"]["uuid"]
    assert edges[("ann", "married_to", "bob")]["undirected"]
    assert not account["undirected"]
    # No email, no data file, no account nodes.
    assert set(edges) == {
        ("ann", "account", "reddit"),
        ("ann", "uses", "where"),
        ("ann", "works_for", "acme"),
        ("ann", "married_to", "bob"),
    }


def test_other_kinds_go_to_the_account_owner(session, g):
    edges = edges_of(request_graph(session, g["bob"]["uuid"]), g)
    knows = edges[("bob", "interacts_with", "who")]
    assert knows["label"] == "interacts with (puppet)"


def test_unknown_ends_and_direct_links(session, g):
    graph = request_graph(session, g["reddit"]["uuid"], depth=2)
    edges = edges_of(graph, g)
    assert ("reddit", "run_by", "inc") in edges
    assert ("inc", "website", "site") in edges
    unknown = edges_of(request_graph(session, g["who"]["uuid"]), g)
    assert unknown[("who", "account", "where")]["label"] == "puppet"


def test_depth_counts_steps_between_entities(session, g):
    depths = nodes_of(request_graph(session, g["bob"]["uuid"], depth=2), g)
    assert depths["ann"] == 1
    assert depths["reddit"] == 2  # bob - ann - reddit: no account node between


def test_type_filter(session, g):
    graph = request_graph(session, g["ann"]["uuid"], types=["person", "organization"])
    assert set(nodes_of(graph, g)) == {"ann", "bob", "acme"}
    # Hiding a type doesn't leave its neighbours behind it.
    graph = request_graph(
        session, g["bob"]["uuid"], depth=3, types=["person", "platform", "webpage"]
    )
    assert set(nodes_of(graph, g)) == {"bob", "ann", "reddit"}


def test_center_is_always_shown(session, g):
    graph = request_graph(session, g["ann"]["uuid"], types=["organization"])
    assert nodes_of(graph, g) == {"ann": 0, "acme": 1}
    # An account in the center shows its owner and platform.
    graph = request_graph(session, g["account"]["uuid"])
    assert nodes_of(graph, g) == {"account": 0, "ann": 1, "reddit": 1}
    graph = request_graph(session, g["email"]["uuid"])
    assert nodes_of(graph, g) == {"email": 0, "ann": 1}


def test_class_and_kind_filters(session, g):
    def shown(**filters):
        return set(edges_of(request_graph(session, g["ann"]["uuid"], **filters), g))

    assert ("ann", "married_to", "bob") not in shown(hidden_classes=["family"])
    assert ("ann", "works_for", "acme") not in shown(hidden_classes=["employment"])
    assert ("ann", "uses", "where") not in shown(hidden_classes=["other"])
    assert ("ann", "account", "reddit") not in shown(hidden_classes=["account"])
    assert shown(hidden_kinds=["works_for"]) == {
        ("ann", "account", "reddit"),
        ("ann", "uses", "where"),
        ("ann", "married_to", "bob"),
    }
    # A kind in two classes is shown while either is.
    create_relationship_class(session, "work", ["works_for"])
    assert ("ann", "works_for", "acme") in shown(hidden_classes=["employment"])
    assert ("ann", "works_for", "acme") not in shown(
        hidden_classes=["employment", "work"]
    )


def test_project_graph(session, g, project):
    graph = request_graph(session, project)
    assert set(nodes_of(graph, g)) == {
        "ann",
        "bob",
        "site",
        "inc",
        "acme",
        "reddit",
        "who",
        "where",
    }
    graph = request_graph(session, project, types=["person"])
    assert set(nodes_of(graph, g)) == {"ann", "bob"}
    assert set(edges_of(graph, g)) == {("ann", "married_to", "bob")}


def test_raw_graph_has_everything(session, g):
    raw = request_graph(session, g["ann"]["uuid"], raw=True)
    assert {"account", "email", "puppet"} <= set(nodes_of(raw, g))


def test_graph_api_filters(client, g):
    url = f"/api/elements/{g['ann']['uuid']}/graph"
    body = client.get(url, params={"types": "person", "hide_classes": "family"}).json()
    assert [n["uuid"] for n in body["nodes"]] == [str(g["ann"]["uuid"])]
    body = client.get(url, params={"hide_kinds": "account,uses"}).json()
    assert {e["kind"] for e in body["edges"]} == {"works_for", "married_to"}
    edge = client.get(url).json()["edges"]
    assert any(e["element_type"] == "account" and e["label"] == "ann" for e in edge)


def test_graph_page_filters(client, g, project):
    page = client.get(f"/projects/{project}/graph/{g['ann']['uuid']}").text
    assert 'id="edge-toggles"' in page
    assert 'data-class="family"' in page and 'data-class="other"' in page
    assert 'data-class="account"' in page
    assert 'data-kind="married_to"' in page
    assert 'value="unknown"' in page and 'value="identifier"' not in page


def test_view_settings_keep_filters(session, g, project):
    settings = {
        "hidden_types": ["webpage"],
        "hidden_classes": ["account"],
        "hidden_kinds": ["uses"],
    }
    view = create_graph_view(session, project, name="people", settings=settings)
    saved = request_graph_view(session, project, view["uuid"])["settings"]
    assert {k: saved[k] for k in settings} == settings
    # A view saved before #89 has no class or kind filters.
    row = session.get(GraphView, session.query(GraphView.id).scalar())
    row.settings = {"hidden_types": ["identifier"], "layout": "force"}
    session.commit()
    old = request_graph_view(session, project, view["uuid"])["settings"]
    assert old["hidden_classes"] == [] and old["hidden_kinds"] == []

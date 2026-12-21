"""Saved graph views (#55): named, per-project views of the graph that can
be applied again, updated, renamed and deleted."""

import pytest

from hominy.main.api import (
    DuplicateError,
    InvalidValueError,
    MissingFieldError,
    NotFoundError,
)
from hominy.organization.api import create_organization
from hominy.person.api import create_person, delete_person
from hominy.project.api import (
    create_graph_view,
    create_project,
    delete_graph_view,
    delete_project,
    remove_from_project,
    request_graph_view,
    request_graph_views,
    update_graph_view,
)
from hominy.relationship.api import create_relationship

SETTINGS = {
    "hidden_types": ["webpage"],
    "hidden_classes": ["family"],
    "hidden_kinds": ["works_for"],
    "layout": "fixed",
    "spacing": 1.5,
    "edge_labels": False,
}


@pytest.fixture
def some(session, project):
    p = [project]
    ann = create_person(session, project_uuids=p, name="ann")
    bob = create_person(session, project_uuids=p, name="bob")
    acme = create_organization(session, project_uuids=p, name="acme")
    works = create_relationship(
        session, from_uuid=ann["uuid"], to_uuid=acme["uuid"], kind="works_for"
    )
    return {"ann": ann, "bob": bob, "acme": acme, "works": works}


def _view(some, **values):
    ann, acme = some["ann"]["uuid"], some["acme"]["uuid"]
    return {
        "name": "ann at work",
        "center_uuid": ann,
        "depth": 2,
        "settings": SETTINGS,
        "nodes": [
            {"uuid": ann, "x": 0, "y": 0, "fixed": True},
            {"uuid": acme, "x": 110.5, "y": -20, "fixed": True},
        ],
        "edges": [
            {
                "source": ann,
                "target": acme,
                "kind": "works_for",
                "uuid": some["works"]["uuid"],
            }
        ],
    } | values


def test_create_and_request(session, project, some):
    view = create_graph_view(session, project, **_view(some))
    assert view["name"] == "ann at work"
    assert view["project_uuid"] == project
    assert view["center_uuid"] == some["ann"]["uuid"]
    assert view["center_name"] == "ann"
    assert view["depth"] == 2
    assert view["settings"] == SETTINGS
    assert view["node_count"] == 2
    assert view["nodes"][1] == {
        "uuid": str(some["acme"]["uuid"]),
        "x": 110.5,
        "y": -20,
        "fixed": True,
    }
    assert view["edges"][0]["kind"] == "works_for"
    assert request_graph_view(session, project, view["uuid"]) == view

    # The list leaves the nodes and edges out.
    (summary,) = request_graph_views(session, project)
    assert summary["name"] == "ann at work" and summary["node_count"] == 2
    assert "nodes" not in summary


def test_defaults_and_whole_project(session, project, some):
    view = create_graph_view(session, project, name="everything")
    assert view["center_uuid"] == project  # the whole project's graph
    assert view["depth"] == 1
    assert view["settings"] == {
        "hidden_types": [],
        "hidden_classes": [],
        "hidden_kinds": [],
        "layout": "force",
        "spacing": 1.0,
        "edge_labels": True,
    }
    # Naming the project as the center is the same thing.
    view = create_graph_view(session, project, name="all", center_uuid=project)
    assert view["center_uuid"] == project


def test_names_are_required_and_unique_in_a_project(session, project, some):
    for name in (None, "", "   "):
        with pytest.raises(MissingFieldError):
            create_graph_view(session, project, name=name)
    with pytest.raises(InvalidValueError):
        create_graph_view(session, project, name="x" * 129)
    create_graph_view(session, project, name="  ann   at work ")
    assert request_graph_views(session, project)[0]["name"] == "ann at work"
    with pytest.raises(DuplicateError):
        create_graph_view(session, project, name="Ann at Work")
    # Another project can use the same name.
    other = create_project(session, name="other")["uuid"]
    create_graph_view(session, other, name="ann at work")


def test_center_must_be_in_the_project(session, project, some):
    other = create_project(session, name="other")["uuid"]
    zed = create_person(session, project_uuids=[other], name="zed")
    with pytest.raises(InvalidValueError):
        create_graph_view(session, project, name="v", center_uuid=zed["uuid"])
    with pytest.raises(InvalidValueError):
        create_graph_view(session, project, name="v", depth=5)


def test_update_rename_and_delete(session, project, some):
    view = create_graph_view(session, project, **_view(some))
    create_graph_view(session, project, name="other view")

    # Updating the graph keeps the name.
    moved = update_graph_view(
        session,
        project,
        view["uuid"],
        center_uuid=some["bob"]["uuid"],
        depth=1,
        nodes=[{"uuid": some["bob"]["uuid"], "x": 0, "y": 0}],
        edges=[],
    )
    assert moved["name"] == "ann at work"
    assert moved["center_uuid"] == some["bob"]["uuid"]
    assert moved["node_count"] == 1 and moved["edges"] == []
    assert moved["settings"] == SETTINGS  # not given, so unchanged
    assert moved["updated_at"] >= view["updated_at"]

    # Renaming keeps the graph; names stay unique, but a view can keep its own.
    renamed = update_graph_view(session, project, view["uuid"], name="bob alone")
    assert renamed["name"] == "bob alone" and renamed["node_count"] == 1
    update_graph_view(session, project, view["uuid"], name="Bob Alone")
    with pytest.raises(DuplicateError):
        update_graph_view(session, project, view["uuid"], name="other view")
    with pytest.raises(MissingFieldError):
        update_graph_view(session, project, view["uuid"], name="")

    delete_graph_view(session, project, view["uuid"])
    assert [v["name"] for v in request_graph_views(session, project)] == ["other view"]
    with pytest.raises(NotFoundError):
        request_graph_view(session, project, view["uuid"])


def test_views_belong_to_their_project(session, project, some):
    view = create_graph_view(session, project, **_view(some))
    other = create_project(session, name="other")["uuid"]
    with pytest.raises(NotFoundError):
        request_graph_view(session, other, view["uuid"])
    with pytest.raises(NotFoundError):
        delete_graph_view(session, other, view["uuid"])


def test_center_gone(session, project, some):
    """A view whose center is deleted, or leaves the project, shows the whole
    project instead."""
    view = create_graph_view(session, project, **_view(some))
    bob_view = create_graph_view(
        session, project, name="bob", center_uuid=some["bob"]["uuid"]
    )
    delete_person(session, some["ann"]["uuid"])
    assert request_graph_view(session, project, view["uuid"])["center_uuid"] == (
        project
    )
    other = create_project(session, name="other")["uuid"]
    from hominy.project.api import add_to_project

    add_to_project(session, other, some["bob"]["uuid"])
    remove_from_project(session, project, some["bob"]["uuid"])
    assert request_graph_view(session, project, bob_view["uuid"])["center_uuid"] == (
        project
    )


def test_views_go_with_their_project(session):
    project = create_project(session, name="empty")["uuid"]
    create_graph_view(session, project, name="v")
    delete_project(session, project)
    from sqlalchemy import func, select

    from hominy.project.models import GraphView

    assert session.scalar(select(func.count()).select_from(GraphView)) == 0


#
# JSON API
#


def _json(view):
    return {k: str(v) if k == "center_uuid" else v for k, v in view.items()} | {
        "nodes": [n | {"uuid": str(n["uuid"])} for n in view["nodes"]],
        "edges": [
            e | {k: str(e[k]) for k in ("source", "target", "uuid")}
            for e in view["edges"]
        ],
    }


def test_json_routes(client, project, some):
    url = f"/api/projects/{project}/views"
    created = client.post(url, json=_json(_view(some)))
    assert created.status_code == 201, created.text
    view = created.json()
    assert view["center_name"] == "ann" and view["depth"] == 2
    assert client.post(url, json={"name": "ANN AT WORK"}).status_code == 409
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"name": "v", "depth": 9}).status_code == 422
    bad_node = {"name": "v", "nodes": [{"uuid": str(project), "x": "far"}]}
    assert client.post(url, json=bad_node).status_code == 422

    assert [v["name"] for v in client.get(url).json()] == ["ann at work"]
    one = f"{url}/{view['uuid']}"
    assert client.get(one).json() == view
    patched = client.patch(one, json={"name": "renamed"}).json()
    assert patched["name"] == "renamed" and patched["nodes"] == view["nodes"]
    assert client.delete(one).status_code == 204
    assert client.get(one).status_code == 404
    assert client.get(url).json() == []


#
# Web UI
#


def test_graph_page_applies_a_view(client, project, some):
    view = create_graph_view_via(client, project, some)
    ann, bob = some["ann"]["uuid"], some["bob"]["uuid"]
    # The view's own center: the page carries the view for graph.js.
    page = client.get(f"/projects/{project}/graph/{ann}?view={view['uuid']}")
    assert page.status_code == 200
    assert '"view": {' in page.text and "ann at work" in page.text
    assert 'id="view-select"' in page.text
    assert "<option selected>2</option>" in page.text  # the view's depth
    # Another center redirects to the view's.
    other = client.get(
        f"/projects/{project}/graph/{bob}?view={view['uuid']}", follow_redirects=False
    )
    assert other.status_code in (302, 307)
    assert other.headers["location"] == (
        f"/projects/{project}/graph/{ann}?view={view['uuid']}"
    )
    # Outside a project the view's project is named in the address.
    outside = client.get(f"/graph/{bob}?view={view['uuid']}", follow_redirects=False)
    assert outside.status_code == 404  # no project to look the view up in
    outside = client.get(
        f"/graph/{bob}?project={project}&view={view['uuid']}", follow_redirects=False
    )
    assert outside.headers["location"] == (
        f"/graph/{ann}?view={view['uuid']}&project={project}"
    )
    # An unknown view.
    assert client.get(f"/projects/{project}/graph/{ann}?view={bob}").status_code == 404
    # The project page lists its views.
    detail = client.get(f"/projects/{project}").text
    assert "Saved graph views" in detail
    assert f"/projects/{project}/graph/{ann}?view={view['uuid']}" in detail


def create_graph_view_via(client, project, some):
    response = client.post(f"/api/projects/{project}/views", json=_json(_view(some)))
    assert response.status_code == 201
    return response.json()

"""The server-rendered web UI, through FastAPI's TestClient."""

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from hominy.datafile.api import create_datafile, request_datafile
from hominy.identifier.api import create_identifier, request_aliases
from hominy.main.api import (
    InvalidValueError,
    NotFoundError,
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
from hominy.place.api import create_place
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
def sample(session, project):
    """A person with an account, an email, an employer and a project."""
    jd = create_person(session, project_uuids=[project], name="jd", fullname="Jane Doe")
    acme = create_organization(session, project_uuids=[project], name="acme")
    github = create_platform(
        session,
        project_uuids=[project],
        name="GitHub",
        profile_url="https://github.com/{}",
    )
    account = create_account(
        session,
        project_uuids=[project],
        username="jdoe",
        platform_uuid=github["uuid"],
        person_uuid=jd["uuid"],
    )
    email = create_identifier(
        session, project_uuids=[project], kind="email", value="jd@example.com"
    )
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


def test_request_graph(session, sample, project):
    """Nodes are entities; the account is an edge from its owner to its
    platform, and the email isn't drawn."""
    jd = sample["jd"]["uuid"]
    graph = request_graph(session, jd)
    nodes = {n["uuid"]: n for n in graph["nodes"]}
    assert graph["center"] == jd
    assert graph["project"] == project  # jd's first project
    assert nodes[jd]["depth"] == 0
    github = sample["github"]["uuid"]
    assert set(nodes) == {jd, sample["acme"]["uuid"], github}
    assert nodes[github]["depth"] == 1
    edges = {(e["source"], e["kind"], e["target"]): e for e in graph["edges"]}
    account = edges[(jd, "account", github)]
    assert account["uuid"] == sample["account"]["uuid"]
    assert account["element_type"] == "account"
    assert account["label"] == "jdoe"
    works = edges[(jd, "works_for", sample["acme"]["uuid"])]
    assert works["uuid"] == sample["works"]["uuid"]
    assert works["element_type"] == "relationship"
    assert works["label"] == "works for"
    assert not graph["truncated"]

    # The raw graph has every element and link.
    raw = request_graph(session, jd, depth=2, raw=True)
    deeper = {n["uuid"]: n["depth"] for n in raw["nodes"]}
    assert deeper[github] == 2
    assert deeper[sample["account"]["uuid"]] == 1
    assert deeper[sample["email"]["uuid"]] == 1


def test_graph_stays_in_one_project(session, sample, project):
    jd, case = sample["jd"]["uuid"], sample["case"]["uuid"]
    # Only jd is in "case 1", so its graph there is just jd.
    graph = request_graph(session, jd, project_uuid=case)
    assert [n["uuid"] for n in graph["nodes"]] == [jd]
    assert graph["project"] == case
    # A project's graph is all of its members; the project isn't a node.
    whole = request_graph(session, project)
    assert whole["center"] == whole["project"] == project
    assert {n["uuid"] for n in whole["nodes"]} == {
        sample["jd"]["uuid"],
        sample["acme"]["uuid"],
        sample["github"]["uuid"],
    }  # entities only: no account, no email
    assert {n["depth"] for n in whole["nodes"]} == {0}
    assert len(whole["edges"]) == 2  # works_for and the account
    with pytest.raises(InvalidValueError):
        request_graph(session, sample["acme"]["uuid"], project_uuid=case)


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
    assert len(body["nodes"]) == 3
    assert len(client.get(url + "&raw=true").json()["nodes"]) == 6
    assert body["project"] is not None
    url = f"/api/elements/{sample['jd']['uuid']}/graph?project={sample['case']['uuid']}"
    assert len(client.get(url).json()["nodes"]) == 1
    assert (
        client.get(
            "/api/elements/00000000-0000-0000-0000-000000000000/graph"
        ).status_code
        == 404
    )


#
# Pages
#


def test_home(client, sample, project):
    """The landing page lists the projects, with what's in each."""
    page = client.get("/")
    assert page.status_code == 200
    assert "case 1" in page.text and "test project" in page.text
    case = sample["case"]["uuid"]
    assert f'href="/projects/{case}/people"' in page.text  # 1 person
    assert "1 person" in page.text
    assert f'href="/projects/{project}/graph/{project}"' in page.text
    assert f'href="/projects/{case}/organizations"' not in page.text  # none
    assert '<script src="/static/vendor/htmx-2.0.11.min.js">' in page.text


#
# Pages inside a project
#


def test_project_pages(client, session, sample, project):
    case = sample["case"]["uuid"]
    base = f"/projects/{case}"
    # Lists show only the project's elements, and links stay inside it.
    people = client.get(f"{base}/people").text
    assert ">jd<" in people
    assert f'href="{base}/people/{sample["jd"]["uuid"]}"' in people
    assert f'href="{base}/organizations"' in people  # nav
    assert client.get(f"{base}/organizations").text.count("acme") == 0
    assert "acme" in client.get(f"/projects/{project}/organizations").text
    # Relationships: those between the project's members.
    rels = client.get(f"/projects/{project}/relationships").text
    assert "works_for" in rels
    assert ">jd</a>" not in client.get(f"{base}/relationships").text

    # Detail pages only for members; search only finds members.
    assert client.get(f"{base}/people/{sample['jd']['uuid']}").status_code == 200
    acme = sample["acme"]["uuid"]
    assert client.get(f"{base}/organizations/{acme}").status_code == 404
    assert ">acme<" not in client.get(f"{base}/search?q=acme").text
    assert ">acme<" in client.get(f"/projects/{project}/search?q=acme").text
    assert "acme" not in client.get(f"{base}/pick?field=x&q=acme").text

    # The project's own page counts its members, by type.
    home = client.get(base).text
    assert f'href="{base}/people"' in home and f'href="{base}/graph/{case}"' in home
    assert '<a href="/">Projects</a>' in home  # breadcrumb back to the list

    # New records go in the current project without asking.
    create_project(session, name="third")
    form = client.get(f"{base}/places/new").text
    assert f'name="project_uuids" value="{case}"' in form
    response = client.post(
        f"{base}/places/new",
        data={"name": "office", "project_uuids": str(case)},
        follow_redirects=False,
    )
    assert response.headers["location"].startswith(f"{base}/places/")

    # The graph stays in the project.
    graph = client.get(f"{base}/graph/{sample['jd']['uuid']}").text
    assert f'"prefix": "{base}"' in graph
    assert client.get(f"{base}/graph/{acme}").status_code == 404
    assert (
        client.get(f"{base}/graph").headers.get("location") is None
    )  # redirect followed
    # An unknown project is a 404.
    missing = "/projects/00000000-0000-0000-0000-000000000000/people"
    assert client.get(missing).status_code == 404


def test_static_files(client):
    for path in [
        "/static/hominy.css",
        "/static/graph.js",
        "/static/graph-labels.js",
        "/static/graph-selection.js",
        "/static/vendor/htmx-2.0.11.min.js",
        "/static/vendor/d3-7.9.2.min.js",
    ]:
        assert client.get(path).status_code == 200, path


GRAPH_LABELS_JS = Path(__file__).parent.parent / "hominy/ui/static/graph-labels.js"


def stack_edge_labels(edges):
    """Run graph-labels.js's stackEdgeLabels in Node; returns each edge's
    label offset, by kind."""
    script = (
        f"const {{ stackEdgeLabels }} = require({json.dumps(str(GRAPH_LABELS_JS))});"
        f"const edges = stackEdgeLabels({json.dumps(edges)});"
        "const offsets = edges.map((e) => [e.kind, e.labelOffset]);"
        "console.log(JSON.stringify(Object.fromEntries(offsets)));"
    )
    result = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_graph_stacks_labels_of_parallel_edges():
    """Labels of edges between the same two nodes are stacked around the
    line's midpoint instead of drawn on top of each other (#62)."""
    edges = [
        {"source": "a", "target": "b", "kind": "works_for", "uuid": "1"},
        # The reverse direction is the same pair of nodes.
        {"source": "b", "target": "a", "kind": "manages", "uuid": "2"},
        {"source": "a", "target": "b", "kind": "founded", "uuid": "3"},
        {"source": "a", "target": "c", "kind": "knows", "uuid": "4"},
        # Ends already resolved to nodes by d3.forceLink.
        {"source": {"uuid": "c"}, "target": {"uuid": "d"}, "kind": "married_to"},
        {"source": {"uuid": "d"}, "target": {"uuid": "c"}, "kind": "friend_of"},
    ]
    offsets = stack_edge_labels(edges)
    # a-b: three labels in kind order, 12px apart, centered on the line.
    assert [offsets["founded"], offsets["manages"], offsets["works_for"]] == [
        -12,
        0,
        12,
    ]
    # A lone edge keeps its label where it always was.
    assert offsets["knows"] == 0
    assert [offsets["friend_of"], offsets["married_to"]] == [-6, 6]


def test_graph_page_loads_label_script(client, sample):
    page = client.get(f"/graph/{sample['jd']['uuid']}").text
    assert page.index("/static/graph-labels.js") < page.index("/static/graph.js")


GRAPH_SELECTION_JS = GRAPH_LABELS_JS.with_name("graph-selection.js")


def run_selection_js(expression):
    """Evaluate an expression on graph-selection.js's functions in Node."""
    script = (
        f"const s = require({json.dumps(str(GRAPH_SELECTION_JS))});"
        f"console.log(JSON.stringify({expression}));"
    )
    result = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_graph_selection_toggles_nodes():
    """Shift-clicking adds a node, or takes it out again (#94)."""
    assert run_selection_js("[...s.toggled(new Set(['a']), 'b')]") == ["a", "b"]
    assert run_selection_js("[...s.toggled(new Set(['a', 'b']), 'a')]") == ["b"]
    # The set passed in is left alone.
    unchanged = (
        "(() => { const a = new Set(['a']); s.toggled(a, 'b'); return [...a]; })()"
    )
    assert run_selection_js(unchanged) == ["a"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
@pytest.mark.parametrize(
    "corners",
    [
        "{x: -10, y: -10}, {x: 20, y: 5}",
        "{x: 20, y: 5}, {x: -10, y: -10}",
        "{x: -10, y: 5}, {x: 20, y: -10}",
    ],
)
def test_graph_lasso_picks_nodes_inside(corners):
    """The lasso takes the nodes inside it, whichever way it's drawn (#94)."""
    nodes = [
        {"uuid": "inside", "x": 0, "y": 0},
        {"uuid": "on the edge", "x": 20, "y": 5},
        {"uuid": "right of it", "x": 21, "y": 0},
        {"uuid": "below it", "x": 0, "y": 6},
        {"uuid": "not placed yet"},
    ]
    picked = run_selection_js(
        f"s.nodesInRect({json.dumps(nodes)}, s.rectBetween({corners}))"
        ".map((n) => n.uuid)"
    )
    assert picked == ["inside", "on the edge"]


def test_graph_page_loads_selection_script(client, sample):
    page = client.get(f"/graph/{sample['jd']['uuid']}").text
    assert page.index("/static/graph-selection.js") < page.index("/static/graph.js")


@pytest.mark.parametrize("t", TYPES, ids=lambda t: t.plural)
def test_library_pages(client, sample, t):
    page = client.get(f"/{t.plural}")
    assert page.status_code == 200
    assert t.label_plural in page.text


def test_library_shows_and_filters(client, session, sample, project):
    create_person(session, project_uuids=[project], name="bob")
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


def test_library_pages_through(client, session, project):
    for i in range(55):
        create_person(session, project_uuids=[project], name=f"p{i:02d}")
    first = client.get("/people").text
    assert ">p49<" in first and ">p50<" not in first
    assert "offset=50" in first
    second = client.get("/people?offset=50").text
    assert ">p50<" in second and ">p54<" in second and ">p00<" not in second


@pytest.mark.parametrize("t", TYPES, ids=lambda t: t.plural)
def test_detail_and_edit_pages(client, session, sample, t, project):
    uuid = (
        t.request_many(session, limit=1)[0]["uuid"]
        if t.request_many(session, limit=1)
        else t.create(session, name="x", project_uuids=[project])["uuid"]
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


def test_create_person(client, session, project):
    # With one project, the form puts new elements in it.
    form = client.get("/people/new").text
    assert f'name="project_uuids" value="{project}"' in form
    response = client.post(
        "/people/new",
        data={
            "name": "bob",
            "fullname": "Bob Roe",
            "sex": "",
            "url": "",
            "project_uuids": str(project),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    bob = request_people(session, q="bob")[0]
    assert response.headers["location"] == f"/people/{bob['uuid']}"
    assert bob["fullname"] == "Bob Roe"
    assert bob["sex"] is None
    assert bob["project_uuids"] == [project]


def test_create_needs_a_project(client, session, project):
    other = create_project(session, name="other")["uuid"]
    # With several projects, a page asks which one first.
    chooser = client.get("/people/new").text
    assert f"/people/new?project={other}" in chooser
    assert "<form" not in chooser.split("<main", 1)[-1]
    form = client.get(f"/people/new?project={other}").text
    assert f'name="project_uuids" value="{other}"' in form
    # Without a project the CRUD layer refuses it.
    response = client.post("/people/new", data={"name": "nobody"})
    assert "in any project" in response.text
    assert request_people(session, q="nobody") == []


def test_create_with_no_projects(client):
    page = client.get("/people/new").text
    assert "there aren't any yet" in page and 'href="/projects/new"' in page


def test_form_choices_are_limited_to_the_project(client, session, sample):
    case = sample["case"]["uuid"]
    form = client.get(f"/accounts/new?project={case}").text
    assert str(sample["github"]["uuid"]) not in form  # in another project
    assert str(sample["jd"]["uuid"]) in form
    picks = client.get(f"/pick?field=x&q=a&projects={case}").text
    assert ">jd<" not in picks or "acme" not in picks
    assert "acme" not in picks


def test_create_with_htmx_redirects(client, session, project):
    response = client.post(
        "/places/new", data={"name": "home", "project_uuids": str(project)}, headers=HX
    )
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


def test_create_account_with_username(client, session, sample, project):
    response = client.post(
        "/accounts/new",
        data={
            "project_uuids": str(project),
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


def test_add_linked_dialog(client, session, sample, project):
    jd = sample["jd"]["uuid"]
    dialog = client.get(f"/people/new?link={jd}", headers=HX).text
    assert "<html" not in dialog
    assert f'name="link_uuid" value="{jd}"' in dialog
    assert 'value="knows"' in dialog
    # jd's two projects are the choices.
    assert '<select id="d-project" name="project_uuids"' in dialog
    assert str(sample["case"]["uuid"]) in dialog

    response = client.post(
        "/people/new",
        data={
            "project_uuids": str(project),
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


def test_add_linked_uses_direct_reference(client, session, sample, project):
    jd = sample["jd"]["uuid"]
    dialog = client.get(f"/accounts/new?link={jd}", headers=HX).text
    assert re.search(rf'<option value="{jd}" selected>', dialog)
    client.post(
        "/accounts/new",
        data={
            "username": "jd_x",
            "person_uuid": str(jd),
            "link_uuid": str(jd),
            "project_uuids": str(project),
        },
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
    dialog = client.get(f"/places/new?link={case}", headers=HX).text
    assert f'name="project_uuids" value="{case}"' in dialog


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


def test_sources_section(client, session, sample, project):
    uses = sample["uses"]["uuid"]
    datafile = create_datafile(session, project_uuids=[project], name="shot.png")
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
    assert source["method"] == "manual"  # the default for the form

    quoted = client.post(
        f"/elements/{uses}/sources",
        data={"quote": "Email me at jd@example.com", "method": "mining:regex-email"},
        headers=HX,
    ).text
    assert "<blockquote" in quoted and "Email me at jd@example.com" in quoted
    assert "mining:regex-email" in quoted
    client.post(
        f"/elements/{uses}/sources/{request_sources(session, uses)[1]['id']}/delete",
        headers=HX,
    )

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


def test_projects_section(client, session, sample, project):
    acme, case = sample["acme"]["uuid"], sample["case"]["uuid"]
    section = client.post(
        f"/elements/{acme}/projects", data={"project_uuid": str(case)}, headers=HX
    ).text
    assert "case 1" in section
    assert request_element(session, acme)["project_uuids"] == [project, case]
    client.post(f"/elements/{acme}/projects/{case}/delete", headers=HX)
    assert request_element(session, acme)["project_uuids"] == [project]
    # It can't leave its only project: no remove button, and the route refuses.
    section = client.post(
        f"/elements/{acme}/projects/{project}/delete", headers=HX
    ).text
    assert 'role="alert"' in section and "in any project" in section
    assert "Remove from" not in section
    assert request_element(session, acme)["project_uuids"] == [project]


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
    assert request_element(session, acme)  # still in the test project

    # Removing a member from its only project deletes it (after a confirm).
    lone = create_place(session, name="lone", project_uuids=[case])["uuid"]
    page = client.get(f"/projects/{case}").text
    assert "only in this project, so removing it deletes it" in page
    client.post(f"/projects/{case}/members/{lone}/delete", headers=HX)
    with pytest.raises(NotFoundError):
        request_element(session, lone)

    # A project with members can't be deleted.
    page = client.post(f"/projects/{case}/delete").text
    assert 'role="alert"' in page and "still has" in page
    assert request_project(session, case)


def test_datafile_links(client, session, sample, project):
    datafile = create_datafile(session, project_uuids=[project], name="shot.png")[
        "uuid"
    ]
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


def test_undirected_relationship_display(client, session, sample, project):
    jd = sample["jd"]["uuid"]
    pat = create_person(session, project_uuids=[project], name="pat")
    create_relationship(session, from_uuid=pat["uuid"], to_uuid=jd, kind="partner_of")
    # Seen from jd (the "to" end) it still reads "this partner_of pat".
    page = client.get(f"/people/{jd}").text
    row = page.split("partner_of", 1)
    assert row[0].rsplit("<tr>", 1)[1].count("this") == 1
    assert ">pat<" in row[1].split("</tr>", 1)[0]
    edges = client.get(f"/api/elements/{jd}/graph").json()["edges"]
    assert any(e["kind"] == "partner_of" and e["undirected"] for e in edges)


def test_identifier_page_lists_same_value(client, session, sample, project):
    email = sample["email"]["uuid"]
    page = client.get(f"/identifiers/{email}").text
    assert "No other identifier has this value." in page
    other = create_identifier(
        session, project_uuids=[project], kind="email", value="JD@example.com"
    )
    bob = create_person(session, project_uuids=[project], name="bob")
    create_relationship(
        session, from_uuid=bob["uuid"], to_uuid=other["uuid"], kind="uses"
    )
    page = client.get(f"/identifiers/{email}").text
    assert f'/identifiers/{other["uuid"]}"' in page
    assert "held by" in page and f'/people/{bob["uuid"]}"' in page


def test_aliases_section(client, session, sample):
    jd = sample["jd"]["uuid"]
    page = client.get(f"/people/{jd}").text
    assert 'id="aliases"' in page and "Add alias" in page
    section = client.post(
        f"/elements/{jd}/aliases", data={"name": "Janie"}, headers=HX
    ).text
    assert "Janie" in section
    [alias] = request_aliases(session, jd)
    assert (
        client.post(
            f"/elements/{jd}/aliases", data={"name": ""}, headers=HX
        ).text.count('role="alert"')
        == 1
    )
    section = client.post(
        f"/elements/{jd}/aliases/{alias['uuid']}/delete", headers=HX
    ).text
    assert "Janie" not in section and request_aliases(session, jd) == []
    # Not on pages of things without aliases.
    assert (
        'id="aliases"' not in client.get(f"/identifiers/{sample['email']['uuid']}").text
    )

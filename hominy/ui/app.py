"""Web UI routes: server-rendered Jinja pages, with HTMX for live search,
dialogs and in-place updates of page sections.

Most pages work inside one project: ``/projects/<uuid>/people``,
``/projects/<uuid>/graph/<element>`` and so on are the same routes as
``/people`` and ``/graph/<element>``, served by ``ProjectScope`` with the
project as the current one: lists, search, pickers, forms and the graph
then only show that project, and every link stays inside it.

Like the JSON routes, these are thin: every read and write goes through the
CRUD functions in each package's ``api.py``. Forms also work without
JavaScript; when a request comes from HTMX (``HX-Request`` header) the route
returns just the changed fragment instead of redirecting.
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from pydantic import ValidationError
from sqlalchemy.orm import Session

from hominy.datafile import api as datafile_api
from hominy.event import api as event_api
from hominy.identifier import api as identifier_api
from hominy.main import api
from hominy.main import graph as graph_api
from hominy.main.api import NotFoundError
from hominy.main.web import SessionDep
from hominy.project import api as project_api
from hominy.relationship import api as relationship_api
from hominy.relationship import kinds as rel_kinds
from hominy.ui import forms
from hominy.ui.types import BY_PLURAL, BY_TYPE, TYPES, UIType

HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"
templates = Jinja2Templates(directory=HERE / "templates")

#
# The current project
#

PROJECT_PATH = re.compile(r"^/projects/([0-9a-fA-F-]{36})(/.*)?$")
#: Pages that can be served inside a project, by their first path segment.
SCOPED_PAGES = {t.plural for t in TYPES if t.type != "project"} | {
    "search",
    "graph",
    "pick",
    "elements",
    "relationship-kinds",
    "relationship-classes",
    "proposals",
}


class ProjectScope:
    """ASGI middleware: ``/projects/<uuid>/<page>`` serves ``/<page>`` with
    that project as the current one (``request.state.project_uuid``). The
    project's own pages (``/projects/<uuid>``, ``/edit``...) are routed as
    usual, also with the project as the current one."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (m := PROJECT_PATH.match(scope["path"])):
            rest = m.group(2) or ""
            state = dict(
                scope.get("state") or {},
                project_uuid=m.group(1),
                original_path=scope["path"],
            )
            scope = dict(scope, state=state)
            if rest.split("/")[1:2] and rest.split("/")[1] in SCOPED_PAGES:
                scope["path"] = rest
                scope["raw_path"] = rest.encode()
        await self.app(scope, receive, send)


def load_project(request: Request, session: SessionDep) -> None:
    """Router dependency: the current project's record, or a 404."""
    request.state.current_project = None
    uuid = getattr(request.state, "project_uuid", None)
    if uuid is None:
        return
    try:
        project = api.request_element(session, uuid)
    except NotFoundError:
        project = None
    if project is None or project["type"] != "project":
        raise HTTPException(404, "No such project")
    request.state.current_project = project


def current_project(request: Request) -> dict | None:
    return getattr(request.state, "current_project", None)


def project_prefix(project: dict | None) -> str:
    return f"/projects/{project['uuid']}" if project else ""


def scoped(prefix: str, url: str) -> str:
    """``url`` inside the project whose pages start with ``prefix``."""
    if prefix and url.startswith("/") and not url.startswith("/projects/"):
        return prefix + url
    return url


router = APIRouter(include_in_schema=False, dependencies=[Depends(load_project)])

PAGE_SIZE = 50
FORM_ERRORS = (*forms.FORM_ERRORS, ValidationError)

#
# Template helpers
#


def element_url(element: dict) -> str:
    uitype = BY_TYPE.get(element.get("type", ""))
    if uitype is None:
        return f"/elements/{element['uuid']}"
    return f"/{uitype.plural}/{element['uuid']}"


def label_of(element: dict | None) -> str:
    """Something to call an element by, even when it has no name."""
    if not element:
        return "(missing)"
    if element.get("type") == "unknown" and not element.get("name"):
        return "?"
    return (
        element.get("name")
        or element.get("value")
        or element.get("kind")
        or f"{element.get('type', 'element')} {str(element['uuid'])[:8]}"
    )


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.strftime("%Y-%m-%d %H:%M UTC")


def format_event_dates(event: dict) -> str:
    """An event's dates for display: "1972-06-17", "1972 – 1974-08",
    "c. 1972" when they're approximate, or "" when unknown."""
    start, end = event.get("start"), event.get("end")
    if not start:
        return ""
    text = start.replace("T", " ")
    if end:
        text += " – " + end.replace("T", " ")
    return ("c. " if event.get("approximate") else "") + text


@pass_context
def element_url_in_context(ctx, element: dict) -> str:
    """``element_url`` for templates: inside the current project, or else
    inside the element's first project."""
    prefix = ctx.get("prefix", "")
    if not prefix and element and element.get("project_uuids"):
        prefix = f"/projects/{element['project_uuids'][0]}"
    return scoped(prefix, element_url(element))


templates.env.globals.update(
    TYPES=TYPES,
    BY_TYPE=BY_TYPE,
    element_url=element_url_in_context,
    label_of=label_of,
)
templates.env.filters["datetime"] = format_datetime
templates.env.filters["event_dates"] = format_event_dates


def render(request: Request, name: str, status_code: int = 200, **context):
    project = current_project(request)
    context.setdefault("current_project", project)
    context.setdefault("prefix", project_prefix(project))
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def redirect(request: Request, url: str) -> Response:
    """Send the browser to ``url`` (inside the current project): an
    HX-Redirect for HTMX requests, a 303 otherwise."""
    url = scoped(project_prefix(current_project(request)), url)
    if is_htmx(request):
        return Response(status_code=204, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)


def not_found(request: Request, what: str = "That page") -> HTMLResponse:
    return render(request, "not_found.html", status_code=404, what=what)


def get_type(plural: str) -> UIType | None:
    return BY_PLURAL.get(plural)


def names_for(session: Session, uuids) -> dict[UUID, dict]:
    return api.request_elements_by_uuid(session, uuids)


#
# Page sections (each also returned alone after an HTMX update)
#


def notes_context(session: Session, uuid: UUID) -> dict:
    return {"element_uuid": uuid, "notes": api.request_notes(session, uuid)}


def sources_context(session: Session, uuid: UUID) -> dict:
    sources = api.request_sources(session, uuid)
    datafiles = datafile_api.request_datafiles(session, limit=1000)
    return {
        "element_uuid": uuid,
        "sources": sources,
        "datafiles": datafiles,
        "names": names_for(session, [s["datafile_uuid"] for s in sources]),
    }


def aliases_context(session: Session, uuid: UUID) -> dict:
    return {
        "element_uuid": uuid,
        "type": api.request_element(session, uuid)["type"],
        "aliases": identifier_api.request_aliases(session, uuid),
    }


def same_value_context(session: Session, uuid: UUID) -> dict:
    """Other identifiers with the same value (merge candidates) and who holds
    each."""
    rows = [
        {
            "identifier": other,
            "holders": identifier_api.request_holders(session, other["uuid"]),
        }
        for other in identifier_api.request_same_value(session, uuid)
    ]
    return {
        "rows": rows,
        "names": names_for(session, [u for r in rows for u in r["holders"]]),
    }


def relationships_context(session: Session, uuid: UUID) -> dict:
    rels = relationship_api.request_relationships(
        session, element_uuid=uuid, limit=1000
    )
    rows = []
    for rel in rels:
        outgoing = rel["from_uuid"] == uuid
        rows.append(
            {
                "rel": rel,
                # Undirected: always read "this kind other".
                "outgoing": outgoing or rel["undirected"],
                "other_uuid": rel["to_uuid"] if outgoing else rel["from_uuid"],
            }
        )
    element = api.request_element(session, uuid)
    return {
        "element_uuid": uuid,
        # Only elements sharing a project can be linked.
        "scope": ",".join(str(u) for u in element["project_uuids"]),
        "rows": rows,
        "names": names_for(session, [r["other_uuid"] for r in rows]),
        # Only the kinds this type of element can take part in.
        "kinds": forms.kind_options(session, element["type"]),
    }


def projects_context(session: Session, uuid: UUID) -> dict:
    element = api.request_element(session, uuid)
    member_of = element["project_uuids"]
    return {
        "element_uuid": uuid,
        "projects": names_for(session, member_of),
        "member_of": member_of,
        # Leaving its only project would leave it in none: delete it instead.
        "can_leave": len(member_of) > 1,
        "all_projects": [
            p
            for p in project_api.request_projects(session, limit=1000)
            if p["uuid"] not in member_of and p["uuid"] != uuid
        ],
    }


def members_context(session: Session, uitype: UIType, uuid: UUID) -> dict:
    """Members of a project, or the elements a data file is linked to."""
    record = uitype.request_one(session, uuid)
    members = names_for(session, record["element_uuids"])
    if uitype.type == "project":
        for member in members.values():
            # Only in this project: removing it means deleting it.
            member["only_here"] = member["project_uuids"] == [uuid]
    groups: dict[str, list[dict]] = {}
    for uuid_ in record["element_uuids"]:
        if uuid_ in members:
            member = members[uuid_]
            groups.setdefault(member["type"], []).append(member)
    return {
        "uitype": uitype,
        "record": record,
        "groups": [(BY_TYPE.get(t), groups[t]) for t in sorted(groups)],
        "count": len(record["element_uuids"]),
    }


def section(request: Request, template: str, url: str, context: dict, error=None):
    """The re-rendered section for HTMX; otherwise back to the page."""
    if is_htmx(request):
        return render(request, template, s=context, error=error)
    return redirect(request, url)


#
# Home, search, picker
#


@router.get("/")
def home(request: Request, session: SessionDep):
    """The projects, each with what's in it."""
    projects = project_api.request_projects(session, limit=1000)
    counts = {p["uuid"]: api.count_elements(session, p["uuid"]) for p in projects}
    return render(request, "home.html", projects=projects, counts=counts)


def search_results(
    session: Session, q: str, limit: int = 200, project: UUID | None = None
) -> list[dict]:
    """Elements whose name or identifier value matches ``q`` (in ``project``
    if given)."""
    if not q.strip():
        return []
    found = {
        e["uuid"]: e
        for e in api.request_elements(session, q=q, project_uuid=project, limit=limit)
    }
    for e in api.request_elements(
        session, identifier=q, project_uuid=project, limit=limit
    ):
        found.setdefault(e["uuid"], e)
    return list(found.values())


def current_project_uuid(request: Request) -> UUID | None:
    project = current_project(request)
    return project["uuid"] if project else None


def grouped(elements: list[dict]) -> list[tuple[UIType, list[dict]]]:
    groups: dict[str, list[dict]] = {}
    for e in elements:
        groups.setdefault(e["type"], []).append(e)
    return [(t, groups[t.type]) for t in TYPES if t.type in groups]


@router.get("/search")
def search(
    request: Request,
    session: SessionDep,
    q: str = "",
    to: Annotated[str, Query(pattern="^(detail|graph)$")] = "detail",
):
    """Search everything by name or identifier. ``to=graph`` links results
    to their graph view."""
    found = search_results(session, q, project=current_project_uuid(request))
    project_names = names_for(session, {u for e in found for u in e["project_uuids"]})
    context = {
        "q": q,
        "groups": grouped(found),
        "to": to,
        "project_names": project_names,
    }
    if is_htmx(request) and request.headers.get("HX-Target") == "results":
        return render(request, "_search_results.html", **context)
    return render(request, "search.html", **context)


@router.get("/pick")
def pick(
    request: Request,
    session: SessionDep,
    field: str,
    q: str = "",
    projects: str = "",
    kind: str = "",
    end: str = "",
    direction: str = "",
    types: str = "",
):
    """Search results as radio buttons named ``field``, for choosing any
    element in a form. ``projects`` (comma-separated UUIDs) limits them to
    elements in those projects, and ``types`` (comma-separated) to those
    types. With a relationship ``kind``, only types
    that kind allows at ``end`` ("from" or "to") are offered; ``direction``
    (the relationship form's "from" = this → picked) can stand in for
    ``end``."""
    scope = {_maybe_uuid(u) for u in projects.split(",") if u.strip()} - {None}
    if not scope and current_project(request):
        scope = {current_project_uuid(request)}
    if not end and direction:
        end = "to" if direction == "from" else "from"
    only = {t.strip() for t in types.split(",") if t.strip()}
    rule = relationship_api.request_kind_rule(session, kind)
    types = rule.end_types(end) if rule and end in ("from", "to") else None
    results = [
        e
        for e in search_results(session, q, limit=200)
        if e["type"] not in api.NOT_MEMBERS
        and (not scope or scope & set(e["project_uuids"]))
        and (types is None or e["type"] in types)
        and (not only or e["type"] in only)
    ]
    return render(
        request,
        "_pick_results.html",
        field=field,
        q=q,
        results=results[:25],
        # Unknowns go wherever an entity type does; no need to say so.
        types=sorted(types - {rel_kinds.UNKNOWN}) if types is not None else None,
        kind=rel_kinds.clean_kind(kind) if kind else "",
    )


#
# Graph
#


@router.get("/graph")
def graph_index(request: Request):
    if project := current_project(request):
        return RedirectResponse(f"/projects/{project['uuid']}/graph/{project['uuid']}")
    return render(request, "graph_index.html")


@router.get("/graph/{uuid}")
def graph(
    request: Request,
    session: SessionDep,
    uuid: UUID,
    depth: int = 1,
    project: UUID | None = None,
    view: UUID | None = None,
):
    """The graph around an element, inside one of its projects (``project``,
    or its first), or the graph of a whole project. ``view`` applies a saved
    graph view of the project (#55), centered where it was saved."""
    saved = None
    if view is not None:
        try:
            saved = project_api.request_graph_view(
                session, current_project_uuid(request) or project, view
            )
        except (NotFoundError, ValueError, TypeError):
            return not_found(request, "That graph view")
        if saved["center_uuid"] != uuid:
            prefix = project_prefix(current_project(request))
            scope = "" if prefix else f"&project={saved['project_uuid']}"
            return RedirectResponse(
                f"{prefix}/graph/{saved['center_uuid']}?view={view}{scope}"
            )
        depth = saved["depth"]
        project = saved["project_uuid"]
    try:
        element = api.request_element(session, uuid)
    except NotFoundError:
        return not_found(request, "That element")
    if element["type"] == "relationship":
        rel = relationship_api.request_relationship(session, uuid)
        prefix = project_prefix(current_project(request))
        return RedirectResponse(f"{prefix}/graph/{rel['from_uuid']}")
    depth = max(1, min(depth, 4))
    if element["type"] == "project":
        project_uuids = [element["uuid"]]
    else:
        project_uuids = element["project_uuids"]
    if inside := current_project_uuid(request):
        # Inside a project, the graph is that project's.
        if inside not in project_uuids:
            return not_found(request, f"That {element['type']} in this project")
        project_uuids = [inside]
    if project not in project_uuids:
        project = project_uuids[0] if project_uuids else None
    projects = names_for(session, project_uuids)
    known_types = [t for t in TYPES if t.type not in ("relationship", "project")]
    graph_types = [BY_TYPE[t] for t in graph_api.NODE_TYPES]
    edge_groups = graph_edge_groups(session)
    meta = {
        "center": str(element["uuid"]),
        "project": str(project) if project else None,
        "projects": {str(u): label_of(p) for u, p in projects.items()},
        "depth": depth,
        "types": [t.type for t in graph_types],
        "labels": {t.type: t.label for t in known_types},
        "plurals": {t.type: t.plural for t in known_types},
        "prefix": project_prefix(current_project(request)),
        "view": jsonable_encoder(saved) if saved else None,
    }
    return render(
        request,
        "graph.html",
        element=element,
        depth=depth,
        project=project,
        projects=[projects[u] for u in project_uuids if u in projects],
        graph_types=graph_types,
        edge_groups=edge_groups,
        graph_meta=meta,
    )


def graph_edge_groups(session: Session) -> list[dict]:
    """The graph page's edge filters: each relationship class with its
    kinds, then "other" (kinds in no class, and direct links such as a
    platform's organization), then "account"."""
    classes = relationship_api.request_relationship_class_list(session)
    in_classes = {k for c in classes for k in c["kinds"]}
    kinds = set(relationship_api.kind_rules(session)) | set(graph_api._DIRECT_KINDS)
    groups = [
        {
            "name": c["name"],
            "label": c["name"].replace("_", " ").capitalize(),
            "kinds": sorted(c["kinds"]),
        }
        for c in classes
    ]
    groups.append(
        {"name": graph_api.OTHER, "label": "Other", "kinds": sorted(kinds - in_classes)}
    )
    groups.append({"name": graph_api.ACCOUNT, "label": "Accounts", "kinds": []})
    return groups


#
# Any element: redirect, notes, sources, relationships, projects
#


@router.get("/elements/{uuid}")
def element_redirect(request: Request, session: SessionDep, uuid: UUID):
    try:
        return RedirectResponse(element_url(api.request_element(session, uuid)))
    except NotFoundError:
        return not_found(request, "That element")


def _element_page(session: Session, uuid: UUID) -> str:
    return element_url(api.request_element(session, uuid))


@router.post("/elements/{uuid}/notes")
async def add_note(request: Request, session: SessionDep, uuid: UUID):
    form = await request.form()
    text = str(form.get("text", "")).strip()
    error = None
    if text:
        api.create_note(session, uuid, text)
    else:
        error = "A note needs some text."
    return section(
        request,
        "_notes.html",
        _element_page(session, uuid),
        notes_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/notes/{note_id}/delete")
def delete_note(request: Request, session: SessionDep, uuid: UUID, note_id: int):
    api.delete_note(session, note_id)
    return section(
        request,
        "_notes.html",
        _element_page(session, uuid),
        notes_context(session, uuid),
    )


@router.post("/elements/{uuid}/aliases")
async def add_alias(request: Request, session: SessionDep, uuid: UUID):
    form = await request.form()
    error = None
    try:
        identifier_api.add_alias(session, uuid, str(form.get("name", "")))
    except FORM_ERRORS as e:
        session.rollback()
        error = forms.error_message(e)
    return section(
        request,
        "_aliases.html",
        _element_page(session, uuid),
        aliases_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/aliases/{alias_uuid}/delete")
def remove_alias(request: Request, session: SessionDep, uuid: UUID, alias_uuid: UUID):
    error = None
    try:
        identifier_api.remove_alias(session, uuid, alias_uuid)
    except FORM_ERRORS as e:
        session.rollback()
        error = forms.error_message(e)
    return section(
        request,
        "_aliases.html",
        _element_page(session, uuid),
        aliases_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/sources")
async def add_source(request: Request, session: SessionDep, uuid: UUID):
    form = await request.form()
    error = None
    try:
        values = {
            "url": str(form.get("url", "")).strip() or None,
            "retrieved_at": forms.parse_datetime(form.get("retrieved_at")),
            "confidence": str(form.get("confidence", "")).strip() or None,
            "datafile_uuid": forms.parse_uuid(form.get("datafile_uuid")),
            "description": str(form.get("description", "")).strip() or None,
            "quote": str(form.get("quote", "")).strip() or None,
        }
        values = {k: v for k, v in values.items() if v is not None}
        if not values:
            raise forms.InvalidValueError(
                "Give at least a URL, a quote or a description."
            )
        values["method"] = str(form.get("method", "")).strip() or "manual"
        api.create_source(session, uuid, **values)
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_sources.html",
        _element_page(session, uuid),
        sources_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/sources/{source_id}/delete")
def delete_source(request: Request, session: SessionDep, uuid: UUID, source_id: int):
    api.delete_source(session, source_id)
    return section(
        request,
        "_sources.html",
        _element_page(session, uuid),
        sources_context(session, uuid),
    )


@router.post("/elements/{uuid}/relationships")
async def add_relationship(request: Request, session: SessionDep, uuid: UUID):
    form = await request.form()
    error = None
    try:
        other = forms.parse_uuid(form.get("other_uuid"))
        if other is None:
            raise forms.InvalidValueError("Choose the other element.")
        outgoing = form.get("direction", "from") == "from"
        api.request_element(session, uuid)  # 404 before creating anything
        values = {
            "from_uuid": uuid if outgoing else other,
            "to_uuid": other if outgoing else uuid,
            "kind": str(form.get("kind", "")).strip() or None,
            "start_date": str(form.get("start_date", "")).strip() or None,
            "end_date": str(form.get("end_date", "")).strip() or None,
        }
        relationship_api.create_relationship(
            session, **{k: v for k, v in values.items() if v is not None}
        )
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_relationships.html",
        _element_page(session, uuid),
        relationships_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/relationships/{rel_uuid}/delete")
def delete_relationship(
    request: Request, session: SessionDep, uuid: UUID, rel_uuid: UUID
):
    relationship_api.delete_relationship(session, rel_uuid)
    return section(
        request,
        "_relationships.html",
        _element_page(session, uuid),
        relationships_context(session, uuid),
    )


@router.post("/elements/{uuid}/projects")
async def join_project(request: Request, session: SessionDep, uuid: UUID):
    form = await request.form()
    error = None
    try:
        project = forms.parse_uuid(form.get("project_uuid"))
        if project is None:
            raise forms.InvalidValueError("Choose a project.")
        project_api.add_to_project(session, project, uuid)
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_projects.html",
        _element_page(session, uuid),
        projects_context(session, uuid),
        error,
    )


@router.post("/elements/{uuid}/projects/{project_uuid}/delete")
def leave_project(
    request: Request, session: SessionDep, uuid: UUID, project_uuid: UUID
):
    error = None
    try:
        project_api.remove_from_project(session, project_uuid, uuid)
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_projects.html",
        _element_page(session, uuid),
        projects_context(session, uuid),
        error,
    )


#
# Project members and data file links
#

MEMBERSHIP = {
    "projects": (project_api.add_to_project, project_api.remove_from_project),
    "datafiles": (datafile_api.link_element, datafile_api.unlink_element),
}


@router.post("/{plural}/{uuid}/members")
async def add_member(request: Request, session: SessionDep, plural: str, uuid: UUID):
    if plural not in MEMBERSHIP:
        return not_found(request)
    add, _remove = MEMBERSHIP[plural]
    uitype = BY_PLURAL[plural]
    form = await request.form()
    error = None
    try:
        member = forms.parse_uuid(form.get("member_uuid"))
        if member is None:
            raise forms.InvalidValueError("Choose an element to add.")
        add(session, uuid, member)
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_members.html",
        f"/{plural}/{uuid}",
        members_context(session, uitype, uuid),
        error,
    )


@router.post("/{plural}/{uuid}/members/{member_uuid}/delete")
def remove_member(
    request: Request, session: SessionDep, plural: str, uuid: UUID, member_uuid: UUID
):
    if plural not in MEMBERSHIP:
        return not_found(request)
    _add, remove = MEMBERSHIP[plural]
    error = None
    try:
        member = api.request_element(session, member_uuid)
        if plural == "projects" and member["project_uuids"] == [uuid]:
            # Its only project: removing it from the project deletes it.
            BY_TYPE[member["type"]].delete(session, member_uuid)
        else:
            remove(session, uuid, member_uuid)
    except FORM_ERRORS as e:
        error = forms.error_message(e)
    return section(
        request,
        "_members.html",
        f"/{plural}/{uuid}",
        members_context(session, BY_PLURAL[plural], uuid),
        error,
    )


#
# Relationship kinds
#


def _kinds_page(request: Request, session: Session, error=None, values=None):
    return render(
        request,
        "kinds.html",
        kinds=relationship_api.request_relationship_kind_list(session),
        types=sorted(rel_kinds.ANY),
        error=error,
        values=values or {},
    )


@router.get("/relationship-kinds")
def relationship_kinds(request: Request, session: SessionDep, edit: str = ""):
    """Every relationship kind and the types it links; add or change
    custom ones (``edit=<name>`` fills the form with one)."""
    values = None
    if edit:
        rule = relationship_api.request_kind_rule(session, edit)
        if rule is not None and not rule.builtin:
            values = {
                "name": rule.name,
                "from_types": sorted(rule.from_types),
                "to_types": sorted(rule.to_types),
                "undirected": rule.undirected,
                "description": rule.description,
                "editing": True,
            }
    return _kinds_page(request, session, values=values)


@router.post("/relationship-kinds")
async def save_relationship_kind(request: Request, session: SessionDep):
    """Add a custom kind, or change the custom kind with that name."""
    form = await request.form()
    name = rel_kinds.clean_kind(str(form.get("name", "")))
    values = {
        "from_types": [str(t) for t in form.getlist("from_types")],
        "to_types": [str(t) for t in form.getlist("to_types")],
        "undirected": form.get("undirected") == "on",
        "description": str(form.get("description", "")).strip() or None,
    }
    try:
        if relationship_api.request_kind_rule(session, name) is None:
            relationship_api.create_relationship_kind(session, name=name, **values)
        else:
            relationship_api.update_relationship_kind(session, name, **values)
    except FORM_ERRORS as e:
        session.rollback()
        return _kinds_page(
            request, session, forms.error_message(e), dict(values, name=name)
        )
    return redirect(request, "/relationship-kinds")


@router.post("/relationship-kinds/{name}/delete")
def delete_relationship_kind(request: Request, session: SessionDep, name: str):
    try:
        relationship_api.delete_relationship_kind(session, name)
    except FORM_ERRORS as e:
        session.rollback()
        return _kinds_page(request, session, forms.error_message(e))
    return redirect(request, "/relationship-kinds")


#
# Relationship classes
#


def _classes_page(request: Request, session: Session, error=None, values=None):
    return render(
        request,
        "classes.html",
        classes=relationship_api.request_relationship_class_list(session),
        kinds=sorted(relationship_api.kind_rules(session)),
        error=error,
        values=values or {},
    )


@router.get("/relationship-classes")
def relationship_classes(request: Request, session: SessionDep, edit: str = ""):
    """Every relationship class and its kinds; add or change classes
    (``edit=<name>`` fills the form with one)."""
    values = None
    if edit:
        try:
            found = relationship_api.request_relationship_class(session, edit)
        except FORM_ERRORS:
            found = None
        if found is not None:
            values = dict(found, editing=True)
    return _classes_page(request, session, values=values)


@router.post("/relationship-classes")
async def save_relationship_class(request: Request, session: SessionDep):
    """Add a class, or change the class with that name."""
    form = await request.form()
    name = rel_kinds.clean_kind(str(form.get("name", "")))
    values = {
        "kinds": [str(k) for k in form.getlist("kinds")],
        "description": str(form.get("description", "")).strip() or None,
    }
    try:
        names = {
            c["name"] for c in relationship_api.request_relationship_class_list(session)
        }
        if name in names:
            relationship_api.update_relationship_class(session, name, **values)
        else:
            relationship_api.create_relationship_class(session, name=name, **values)
    except FORM_ERRORS as e:
        session.rollback()
        return _classes_page(
            request, session, forms.error_message(e), dict(values, name=name)
        )
    return redirect(request, "/relationship-classes")


@router.post("/relationship-classes/{name}/delete")
def delete_relationship_class(request: Request, session: SessionDep, name: str):
    try:
        relationship_api.delete_relationship_class(session, name)
    except FORM_ERRORS as e:
        session.rollback()
        return _classes_page(request, session, forms.error_message(e))
    return redirect(request, "/relationship-classes")


#
# Library, detail, create, edit, delete for each type
#


@router.get("/{plural}")
def library(
    request: Request,
    session: SessionDep,
    plural: str,
    q: str = "",
    kind: str = "",
    rel_class: Annotated[str, Query(alias="class")] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    filters = {}
    if uitype.filter_param and kind:
        filters[uitype.filter_param] = kind
    classes = []
    if uitype.type == "relationship":
        classes = [
            c["name"] for c in relationship_api.request_relationship_class_list(session)
        ]
        if rel_class in classes:
            filters["rel_class"] = rel_class
        else:
            rel_class = ""
    if (inside := current_project_uuid(request)) and uitype.type != "project":
        filters["project_uuid"] = inside
    rows = uitype.request_many(
        session, q=q or None, limit=PAGE_SIZE + 1, offset=offset, **filters
    )
    has_next = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    ref_keys = [c.key for c in uitype.columns if c.key.endswith("_uuid")]
    names = names_for(session, [r[k] for r in rows for k in ref_keys])
    kinds = []
    if uitype.type == "identifier":
        kinds = list(forms.KNOWN_KINDS)
    elif uitype.type == "relationship":
        kinds = relationship_api.request_relationship_kinds(session)
    context = {
        "uitype": uitype,
        "rows": rows,
        "names": names,
        "q": q,
        "kind": kind,
        "kinds": kinds,
        "rel_class": rel_class,
        "classes": classes,
        "offset": offset,
        "page_size": PAGE_SIZE,
        "has_next": has_next,
    }
    if is_htmx(request) and request.headers.get("HX-Target") == "rows":
        return render(request, "_rows.html", **context)
    return render(request, "library.html", **context)


def _maybe_uuid(value) -> UUID | None:
    try:
        return forms.parse_uuid(value)
    except forms.InvalidValueError:
        return None


def _form_context(
    session: Session,
    uitype: UIType,
    values: dict,
    link: dict | None = None,
    projects: list[dict] | None = None,
) -> dict:
    """Context for a create/edit form. ``projects``: the projects the
    element can go in (create) or is in (edit); references are limited to
    elements in them."""
    scope = [p["uuid"] for p in projects] if projects else None
    fields = forms.form_fields(session, uitype, scope)
    context = {
        "uitype": uitype,
        "fields": fields,
        "values": values,
        "link": link,
        "projects": projects or [],
        "scope": ",".join(str(u) for u in scope or []),
        # For the "add linked" relationship: kinds between the two types.
        "kinds": forms.relationship_kinds(session, uitype.type, link["type"])
        if link
        else [],
        "names": {
            str(k): v
            for k, v in names_for(
                session,
                [
                    _maybe_uuid(values.get(f.name))
                    for f in fields
                    if f.widget == "element"
                ],
            ).items()
        },
    }
    return context


def _link_defaults(uitype: UIType, link: dict, values: dict, fields) -> dict:
    """Prefill the "add linked" dialog: a direct reference to the viewed
    element if this type has one, otherwise a relationship."""
    for f in fields:
        if f.widget == "select" and f.target_type == link["type"]:
            values.setdefault(f.name, str(link["uuid"]))
            return {"kind": "", "direction": "from"}
    kind, direction = forms.LINK_DEFAULTS.get(
        (uitype.type, link["type"]), ("related_to", "from")
    )
    return {"kind": kind, "direction": direction}


def _projects_of(session: Session, record: dict) -> list[dict] | None:
    uuids = record.get("project_uuids") or []
    found = names_for(session, uuids)
    return [found[u] for u in uuids if u in found] or None


def _project_choices(
    session: Session, link: dict | None, project: UUID | None
) -> list[dict] | None:
    """The projects a new element can go in: the linked element's (so the
    two share one), the one asked for, or None for "any"."""
    if link is not None:
        if link["type"] == "project":
            return [link]
        found = names_for(session, link["project_uuids"])
        return [found[u] for u in link["project_uuids"] if u in found]
    if project is not None:
        found = names_for(session, [project])
        if project in found and found[project]["type"] == "project":
            return [found[project]]
    return None


@router.get("/{plural}/new")
def new_form(
    request: Request,
    session: SessionDep,
    plural: str,
    link: UUID | None = None,
    project: UUID | None = None,
):
    """Create form. Every element goes in a project: ``project=<uuid>``
    picks it (without it, a page asks which, unless there's only one). With
    ``link=<uuid>`` (the "add linked" dialog), the new element goes in the
    linked element's project and is linked to it by a relationship (or is a
    member of it, if it's a project)."""
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    values: dict = {}
    link_element = None
    if link is not None:
        try:
            link_element = api.request_element(session, link)
        except NotFoundError:
            return not_found(request, "That element")
    projects = _project_choices(
        session, link_element, project or current_project_uuid(request)
    )
    if uitype.type not in api.NOT_MEMBERS:
        if projects is None:
            every = project_api.request_projects(session, limit=1000)
            if len(every) != 1:
                return render(
                    request, "choose_project.html", uitype=uitype, projects=every
                )
            projects = every
        values["project_uuids"] = str(projects[0]["uuid"])
    context = _form_context(session, uitype, values, link_element, projects)
    if link_element:
        context["link_values"] = _link_defaults(
            uitype, link_element, values, context["fields"]
        )
    template = "_dialog_form.html" if is_htmx(request) else "form.html"
    return render(request, template, **context)


@router.post("/{plural}/new")
async def create(request: Request, session: SessionDep, plural: str):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    form = await request.form()
    link_element = None
    try:
        link_uuid = forms.parse_uuid(form.get("link_uuid"))
        if link_uuid is not None:
            link_element = api.request_element(session, link_uuid)
    except FORM_ERRORS:
        link_element = None
    project = _maybe_uuid(form.get("project_uuids"))
    projects = _project_choices(session, link_element, project)
    if project is None and projects and len(projects) == 1:
        project = projects[0]["uuid"]  # the linked project
    context = _form_context(session, uitype, dict(form), link_element, projects)
    values = forms.parse_form(context["fields"], form, creating=True)
    if uitype.type not in api.NOT_MEMBERS:
        values["project_uuids"] = [project] if project else []
    try:
        link_kind = str(form.get("link_kind", "")).strip()
        link_outgoing = form.get("link_direction", "from") == "from"
        if link_element and link_element["type"] != "project" and link_kind:
            # Check the relationship before creating anything.
            ends = (link_element["type"], uitype.type)
            from_type, to_type = ends if link_outgoing else ends[::-1]
            error = rel_kinds.kind_error(
                relationship_api.request_kind_rule(session, link_kind),
                rel_kinds.clean_kind(link_kind),
                from_type,
                to_type,
            )
            if error:
                raise forms.InvalidValueError(error)
        record = uitype.create(session, **values)
        if link_element:
            # (Linked to a project: it's already in it.)
            if link_element["type"] != "project" and link_kind:
                ends = (link_element["uuid"], record["uuid"])
                from_uuid, to_uuid = ends if link_outgoing else ends[::-1]
                relationship_api.create_relationship(
                    session, from_uuid=from_uuid, to_uuid=to_uuid, kind=link_kind
                )
            return redirect(request, element_url(link_element))
        return redirect(request, element_url(record))
    except FORM_ERRORS as e:
        session.rollback()
        context["error"] = forms.error_message(e)
        if link_element:
            context["link_values"] = {
                "kind": form.get("link_kind", ""),
                "direction": form.get("link_direction", "from"),
            }
    template = "_dialog_form.html" if is_htmx(request) else "form.html"
    return render(request, template, status_code=200, **context)


def _outside_project(request: Request, session: Session, record: dict) -> bool:
    """Whether the record isn't in the current project (if there is one)."""
    inside = current_project_uuid(request)
    if inside is None:
        return False
    if record["type"] == "project":
        return record["uuid"] != inside
    if record["type"] == "relationship":
        record = api.request_element(session, record["from_uuid"])
    return inside not in record["project_uuids"]


def _detail_context(session: Session, uitype: UIType, record: dict) -> dict:
    uuid = record["uuid"]
    hidden = {"uuid", "type", "name", "created_at", "updated_at", "project_uuids"}
    fields, collections, refs = [], [], []
    for key, value in record.items():
        if key in hidden:
            continue
        if key == "element_uuids":
            continue  # members section
        if key == "account_uuids" and uitype.type in ("person", "organization"):
            continue  # "Identifiers and accounts" section
        if key.endswith("_uuids"):
            collections.append((forms._label(key.removesuffix("s")) + "s", value))
            refs.extend(value)
        elif key.endswith("_uuid"):
            fields.append((forms._label(key), "ref", value))
            refs.append(value)
        elif key == "url" and value:
            fields.append(("URL", "url", value))
        elif key == "profile_url":
            fields.append(("Profile URL", "text", value))
        elif isinstance(value, bool):
            fields.append((forms._label(key), "text", "yes" if value else None))
        else:
            fields.append((forms._label(key), "text", value))
    context = {
        "uitype": uitype,
        "record": record,
        "fields": fields,
        "collections": collections,
        "names": names_for(session, refs),
        "notes": notes_context(session, uuid),
        "sources": sources_context(session, uuid),
    }
    if uitype.type != "relationship":
        context["relationships"] = relationships_context(session, uuid)
    if uitype.type not in ("event", "relationship", "project"):
        context["timeline"] = event_api.request_timeline(session, uuid)
    if uitype.type != "project":
        context["projects"] = projects_context(session, uuid)
    if "element_uuids" in record:
        context["members"] = members_context(session, uitype, uuid)
    if uitype.type == "project":
        from hominy.proposal.api import request_proposals

        context["counts"] = api.count_elements(session, uuid)
        context["open_proposals"] = len(
            request_proposals(session, project_uuid=uuid, status="open", limit=1000)
        )
        context["graph_views"] = project_api.request_graph_views(session, uuid)
    if uitype.type == "identifier":
        context["same_value"] = same_value_context(session, uuid)
    if uitype.type in identifier_api.ALIAS_HOLDERS:
        context["aliases"] = aliases_context(session, uuid)
    if uitype.type == "unknown":
        context["resolve"] = resolve_context(session, uuid)
    if uitype.type in graph_api.NODE_TYPES:
        from hominy.main.metadata import request_metadata

        context["metadata"] = request_metadata(session, uuid)
    return context


def resolve_context(session: Session, uuid: UUID) -> dict:
    """For an Unknown's "Resolve" box: the types it can become (each with
    why not, if it can't), the accounts it stands in for, and the project
    scope for the "same as" picker."""
    from hominy.unknown.api import conversion_problems
    from hominy.unknown.models import ENTITY_TYPES, Unknown

    unknown = api.get_element(session, Unknown, uuid)
    return {
        "types": [
            (BY_TYPE[t], "; ".join(conversion_problems(session, unknown, t)))
            for t in ENTITY_TYPES
        ],
        "owned": [
            {"uuid": a.uuid, "type": a.type, "name": a.name}
            for a in unknown.owned_accounts
        ],
        "hosted": [
            {"uuid": a.uuid, "type": a.type, "name": a.name}
            for a in unknown.hosted_accounts
        ],
        "scope": ",".join(str(p.uuid) for p in unknown.projects),
        "only_types": ",".join(ENTITY_TYPES),
    }


@router.get("/{plural}/{uuid}")
def detail(request: Request, session: SessionDep, plural: str, uuid: UUID):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    try:
        record = uitype.request_one(session, uuid)
    except NotFoundError:
        return not_found(request, f"That {uitype.label.lower()}")
    if _outside_project(request, session, record):
        return not_found(request, f"That {uitype.label.lower()} in this project")
    return render(request, "detail.html", **_detail_context(session, uitype, record))


@router.get("/{plural}/{uuid}/edit")
def edit_form(request: Request, session: SessionDep, plural: str, uuid: UUID):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    try:
        record = uitype.request_one(session, uuid)
    except NotFoundError:
        return not_found(request, f"That {uitype.label.lower()}")
    if _outside_project(request, session, record):
        return not_found(request, f"That {uitype.label.lower()} in this project")
    values = forms.record_values(record)
    if uitype.type == "account" and record["identifier_uuid"]:
        identifier = api.request_element(session, record["identifier_uuid"])
        values["username"] = identifier["name"] or ""
    context = _form_context(
        session, uitype, values, projects=_projects_of(session, record)
    )
    return render(request, "form.html", record=record, **context)


@router.post("/{plural}/{uuid}/edit")
async def edit(request: Request, session: SessionDep, plural: str, uuid: UUID):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    try:
        record = uitype.request_one(session, uuid)
    except NotFoundError:
        return not_found(request, f"That {uitype.label.lower()}")
    if _outside_project(request, session, record):
        return not_found(request, f"That {uitype.label.lower()} in this project")
    form = await request.form()
    context = _form_context(
        session, uitype, dict(form), projects=_projects_of(session, record)
    )
    values = forms.parse_form(context["fields"], form, creating=False)
    try:
        record = uitype.update(session, uuid, **values)
        return redirect(request, element_url(record))
    except FORM_ERRORS as e:
        session.rollback()
        context["error"] = forms.error_message(e)
    return render(request, "form.html", record=record, **context)


@router.post("/unknowns/{uuid}/convert")
async def convert_unknown(request: Request, session: SessionDep, uuid: UUID):
    """Turn an Unknown into the chosen type, then edit it as that type."""
    from hominy.unknown.api import convert_unknown

    form = await request.form()
    type_ = str(form.get("type") or "")
    try:
        record = convert_unknown(session, uuid, type_)
    except NotFoundError:
        return not_found(request, "That unknown")
    except FORM_ERRORS as e:
        session.rollback()
        return _unknown_error(request, session, uuid, e)
    return redirect(request, element_url(record) + "/edit")


@router.post("/unknowns/{uuid}/merge")
async def merge_unknown(request: Request, session: SessionDep, uuid: UUID):
    """Merge an Unknown into the element it turned out to be."""
    from hominy.main.merge import merge_elements

    form = await request.form()
    try:
        keep = forms.parse_uuid(form.get("keep_uuid"))
        if keep is None:
            raise forms.InvalidValueError("Choose the element it turned out to be.")
        record = merge_elements(session, keep, uuid)
    except NotFoundError:
        return not_found(request, "That element")
    except FORM_ERRORS as e:
        session.rollback()
        return _unknown_error(request, session, uuid, e)
    return redirect(request, element_url(record))


def _unknown_error(request: Request, session: Session, uuid: UUID, error):
    uitype = BY_TYPE["unknown"]
    context = _detail_context(session, uitype, uitype.request_one(session, uuid))
    return render(
        request,
        "detail.html",
        status_code=422,
        error=forms.error_message(error),
        **context,
    )


@router.post("/{plural}/{uuid}/delete")
def delete(request: Request, session: SessionDep, plural: str, uuid: UUID):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    try:
        uitype.delete(session, uuid)
    except NotFoundError:
        return not_found(request, f"That {uitype.label.lower()}")
    except FORM_ERRORS as e:  # e.g. a project that still has members
        session.rollback()
        record = uitype.request_one(session, uuid)
        context = _detail_context(session, uitype, record)
        return render(request, "detail.html", error=forms.error_message(e), **context)
    if plural == "projects":
        return RedirectResponse("/", status_code=303)  # the project list
    return redirect(request, f"/{plural}")

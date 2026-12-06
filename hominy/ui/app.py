"""Web UI routes: server-rendered Jinja pages, with HTMX for live search,
dialogs and in-place updates of page sections.

Like the JSON routes, these are thin: every read and write goes through the
CRUD functions in each package's ``api.py``. Forms also work without
JavaScript; when a request comes from HTMX (``HX-Request`` header) the route
returns just the changed fragment instead of redirecting.
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.orm import Session

from hominy.datafile import api as datafile_api
from hominy.main import api
from hominy.main.api import NotFoundError
from hominy.main.web import SessionDep
from hominy.project import api as project_api
from hominy.relationship import api as relationship_api
from hominy.ui import forms
from hominy.ui.types import BY_PLURAL, BY_TYPE, TYPES, UIType

HERE = Path(__file__).parent
STATIC_DIR = HERE / "static"
templates = Jinja2Templates(directory=HERE / "templates")
router = APIRouter(include_in_schema=False)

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


templates.env.globals.update(
    TYPES=TYPES,
    BY_TYPE=BY_TYPE,
    element_url=element_url,
    label_of=label_of,
)
templates.env.filters["datetime"] = format_datetime


def render(request: Request, name: str, status_code: int = 200, **context):
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def redirect(request: Request, url: str) -> Response:
    """Send the browser to ``url``: an HX-Redirect for HTMX requests, a
    303 otherwise."""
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
        "kinds": forms.relationship_kinds(session),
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
    counts = api.count_elements(session)
    projects = project_api.request_projects(session, limit=20)
    return render(request, "home.html", counts=counts, projects=projects)


def search_results(session: Session, q: str, limit: int = 200) -> list[dict]:
    """Elements whose name or identifier value matches ``q``."""
    if not q.strip():
        return []
    found = {e["uuid"]: e for e in api.request_elements(session, q=q, limit=limit)}
    for e in api.request_elements(session, identifier=q, limit=limit):
        found.setdefault(e["uuid"], e)
    return list(found.values())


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
    groups = grouped(search_results(session, q))
    context = {"q": q, "groups": groups, "to": to}
    if is_htmx(request) and request.headers.get("HX-Target") == "results":
        return render(request, "_search_results.html", **context)
    return render(request, "search.html", **context)


@router.get("/pick")
def pick(
    request: Request, session: SessionDep, field: str, q: str = "", projects: str = ""
):
    """Search results as radio buttons named ``field``, for choosing any
    element in a form. ``projects`` (comma-separated UUIDs) limits them to
    elements in those projects."""
    scope = {_maybe_uuid(u) for u in projects.split(",") if u.strip()} - {None}
    results = [
        e
        for e in search_results(session, q, limit=200)
        if e["type"] not in api.NOT_MEMBERS
        and (not scope or scope & set(e["project_uuids"]))
    ]
    return render(request, "_pick_results.html", field=field, results=results[:25])


#
# Graph
#


@router.get("/graph")
def graph_index(request: Request):
    return render(request, "graph_index.html")


@router.get("/graph/{uuid}")
def graph(
    request: Request,
    session: SessionDep,
    uuid: UUID,
    depth: int = 1,
    project: UUID | None = None,
):
    """The graph around an element, inside one of its projects (``project``,
    or its first), or the graph of a whole project."""
    try:
        element = api.request_element(session, uuid)
    except NotFoundError:
        return not_found(request, "That element")
    if element["type"] == "relationship":
        rel = relationship_api.request_relationship(session, uuid)
        return RedirectResponse(f"/graph/{rel['from_uuid']}")
    depth = max(1, min(depth, 4))
    if element["type"] == "project":
        project_uuids = [element["uuid"]]
    else:
        project_uuids = element["project_uuids"]
    if project not in project_uuids:
        project = project_uuids[0] if project_uuids else None
    projects = names_for(session, project_uuids)
    graph_types = [t for t in TYPES if t.type not in ("relationship", "project")]
    meta = {
        "center": str(element["uuid"]),
        "project": str(project) if project else None,
        "projects": {str(u): label_of(p) for u, p in projects.items()},
        "depth": depth,
        "types": [t.type for t in graph_types],
        "labels": {t.type: t.label for t in graph_types},
        "plurals": {t.type: t.plural for t in graph_types},
    }
    return render(
        request,
        "graph.html",
        element=element,
        depth=depth,
        project=project,
        projects=[projects[u] for u in project_uuids if u in projects],
        graph_types=graph_types,
        graph_meta=meta,
    )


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
        }
        values = {k: v for k, v in values.items() if v is not None}
        if not values:
            raise forms.InvalidValueError("Give at least a URL or a description.")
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
# Library, detail, create, edit, delete for each type
#


@router.get("/{plural}")
def library(
    request: Request,
    session: SessionDep,
    plural: str,
    q: str = "",
    kind: str = "",
    offset: Annotated[int, Query(ge=0)] = 0,
):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    filters = {}
    if uitype.filter_param and kind:
        filters[uitype.filter_param] = kind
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
        "kinds": forms.relationship_kinds(session),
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
    projects = _project_choices(session, link_element, project)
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
        record = uitype.create(session, **values)
        if link_element:
            # (Linked to a project: it's already in it.)
            if link_element["type"] != "project" and (
                kind := str(form.get("link_kind", "")).strip()
            ):
                outgoing = form.get("link_direction", "from") == "from"
                ends = (link_element["uuid"], record["uuid"])
                from_uuid, to_uuid = ends if outgoing else ends[::-1]
                relationship_api.create_relationship(
                    session, from_uuid=from_uuid, to_uuid=to_uuid, kind=kind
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


def _detail_context(session: Session, uitype: UIType, record: dict) -> dict:
    uuid = record["uuid"]
    hidden = {"uuid", "type", "name", "created_at", "updated_at", "project_uuids"}
    fields, collections, refs = [], [], []
    for key, value in record.items():
        if key in hidden:
            continue
        if key == "element_uuids":
            continue  # members section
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
    if uitype.type != "project":
        context["projects"] = projects_context(session, uuid)
    if "element_uuids" in record:
        context["members"] = members_context(session, uitype, uuid)
    return context


@router.get("/{plural}/{uuid}")
def detail(request: Request, session: SessionDep, plural: str, uuid: UUID):
    uitype = get_type(plural)
    if uitype is None:
        return not_found(request)
    try:
        record = uitype.request_one(session, uuid)
    except NotFoundError:
        return not_found(request, f"That {uitype.label.lower()}")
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
    return redirect(request, f"/{plural}")

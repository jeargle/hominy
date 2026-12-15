"""Web UI for graph update proposals: mining a document into a proposal,
crawling the web into one, finding duplicates, and the review page where
items are accepted or rejected and then committed.

Served inside the current project like the other pages
(``/projects/<uuid>/proposals``). Every read and write goes through
``hominy.proposal.api``.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from hominy.main import api
from hominy.main.api import NotFoundError
from hominy.main.web import SessionDep
from hominy.proposal import api as proposal_api
from hominy.ui.app import (
    FORM_ERRORS,
    current_project,
    current_project_uuid,
    is_htmx,
    load_project,
    not_found,
    redirect,
    render,
)

router = APIRouter(include_in_schema=False, dependencies=[Depends(load_project)])

MODES = [
    (
        "build-out",
        "Build out",
        "New people, organizations, places and relationships, and evidence "
        "for what's already in the graph.",
    ),
    (
        "evidence",
        "Evidence only",
        "Only evidence for relationships the graph already has between these elements.",
    ),
]
OPERATION_LABELS = {
    "add_element": "New element",
    "add_relationship": "New relationship",
    "add_source": "Evidence",
    "update_field": "Update",
    "merge": "Merge",
}
#: How many findings are shown under an item (as many become sources).
SHOWN_FINDINGS = proposal_api.MAX_SOURCES


def _user(request: Request) -> str | None:
    user = getattr(request.state, "user", None)
    return user["username"] if user else None


#
# The list
#


@router.get("/proposals")
def proposals(request: Request, session: SessionDep):
    project = current_project_uuid(request)
    rows = proposal_api.request_proposals(session, project_uuid=project, limit=500)
    projects = api.request_elements_by_uuid(session, [r["project_uuid"] for r in rows])
    return render(request, "proposals.html", rows=rows, projects=projects)


#
# Mining a document into a proposal
#


def _mine_context(session: Session, subject: dict, values=None, error=None) -> dict:
    from hominy.ui import forms

    kinds = (
        []
        if subject["type"] == "project"
        else forms.kind_options(session, subject["type"])
    )
    return {
        "subject": subject,
        "modes": MODES,
        "kinds": kinds,
        "values": values or {"mode": "build-out", "depth": "0"},
        "error": error,
    }


@router.get("/proposals/new")
def new_mining(request: Request, session: SessionDep, subject: UUID):
    try:
        element = api.request_element(session, subject)
    except NotFoundError:
        return not_found(request, "That element")
    context = _mine_context(session, element)
    if is_htmx(request):
        return render(request, "_mine_form.html", **context)
    return render(request, "mine.html", **context)


async def _read_upload(form) -> tuple[bytes, str | None, str | None]:
    upload = form.get("file")
    if upload is None or isinstance(upload, str) or not upload.filename:
        return b"", None, None
    return await upload.read(), upload.filename, upload.content_type


@router.post("/proposals/new")
async def create_mining(request: Request, session: SessionDep):
    from hominy.mining.adapters import fetch_document, load_document
    from hominy.mining.app import save_document
    from hominy.mining.nlp import MiningUnavailable

    form = await request.form()
    values = {k: form.get(k) for k in ("subject", "mode", "depth", "url", "text")}
    values["kinds"] = form.getlist("kinds")
    values["save"] = bool(form.get("save"))
    try:
        subject = api.request_element(session, values["subject"])
    except (NotFoundError, ValueError):
        return not_found(request, "That element")

    def fail(message: str):
        context = _mine_context(session, subject, values, message)
        template = "_mine_form.html" if is_htmx(request) else "mine.html"
        return render(request, template, status_code=422, **context)

    data, filename, content_type = await _read_upload(form)
    url = (values["url"] or "").strip() or None
    text = (values["text"] or "").strip()
    try:
        if data:
            document = load_document(
                data, None, filename=filename, content_type=content_type, url=url
            )
        elif text:
            data, filename = text.encode(), "pasted.txt"
            document = load_document(data, "text", url=url)
        elif url:
            document, fetched = fetch_document(url)
            data, filename = fetched.content, fetched.filename
        else:
            return fail("Choose a file, paste some text or give a URL to fetch.")
        if values["save"]:
            document.datafile_uuid = save_document(
                session, [subject["uuid"]], None, data, filename, document
            )
        proposal = proposal_api.propose_mining(
            session,
            document,
            [subject["uuid"]],
            mode=values["mode"] or "build-out",
            depth=int(values["depth"] or 0),
            kinds=values["kinds"] or None,
            project_uuid=current_project_uuid(request),
            created_by=_user(request),
        )
    except ImportError as e:
        return fail(f"{e.name} isn't installed: run `uv sync --extra mining`.")
    except MiningUnavailable as e:
        return fail(str(e))
    except (*FORM_ERRORS, ValueError) as e:
        return fail(str(e))
    return redirect(request, f"/proposals/{proposal['uuid']}")


#
# Crawling the web into a proposal
#


def _graph_seeds(session: Session, request: Request, subject: dict) -> list[str]:
    """The URLs a crawl for ``subject`` starts from in the graph."""
    from hominy.main.models import Element
    from hominy.mining import crawl
    from hominy.project.models import Project

    project = api.get_element(session, Project, current_project_uuid(request))
    element = api.get_element(session, Element, subject["uuid"])
    return crawl.seed_urls(session, [element], project)


def _crawl_context(session, request, subject: dict, values=None, error=None):
    from hominy.mining import crawl

    return {
        "subject": subject,
        "modes": MODES,
        "graph_seeds": _graph_seeds(session, request, subject),
        "max_pages_limit": crawl.PAGE_LIMIT,
        "values": values
        or {
            "mode": "build-out",
            "depth": "0",
            "link_depth": str(crawl.MAX_DEPTH),
            "max_pages": str(crawl.MAX_PAGES),
            "from_graph": True,
        },
        "error": error,
    }


@router.get("/proposals/crawl")
def new_crawl(request: Request, session: SessionDep, subject: UUID):
    try:
        element = api.request_element(session, subject)
    except NotFoundError:
        return not_found(request, "That element")
    context = _crawl_context(session, request, element)
    if is_htmx(request):
        return render(request, "_crawl_form.html", **context)
    return render(request, "crawl.html", **context)


def _lines(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


@router.post("/proposals/crawl")
async def create_crawl(request: Request, session: SessionDep):
    from hominy.mining import crawl
    from hominy.mining.nlp import MiningUnavailable

    form = await request.form()
    keys = ("subject", "mode", "depth", "seeds", "sites", "link_depth", "max_pages")
    values = {k: form.get(k) for k in (*keys, "domains")}
    values["from_graph"] = bool(form.get("from_graph"))
    values["save"] = bool(form.get("save"))
    try:
        subject = api.request_element(session, values["subject"])
    except (NotFoundError, ValueError):
        return not_found(request, "That element")

    def fail(message: str):
        context = _crawl_context(session, request, subject, values, message)
        template = "_crawl_form.html" if is_htmx(request) else "crawl.html"
        return render(request, template, status_code=422, **context)

    try:
        link_depth = int(values["link_depth"] or crawl.MAX_DEPTH)
        max_pages = int(values["max_pages"] or crawl.MAX_PAGES)
        if not 0 <= link_depth <= crawl.DEPTH_LIMIT:
            return fail(f"Follow links at most {crawl.DEPTH_LIMIT} deep.")
        if not 1 <= max_pages <= crawl.PAGE_LIMIT:
            return fail(f"Crawl between 1 and {crawl.PAGE_LIMIT} pages.")
        proposal = proposal_api.propose_crawl(
            session,
            [subject["uuid"]],
            seeds=_lines(values["seeds"]),
            sites=crawl.read_sites(values["sites"] or ""),
            from_graph=values["from_graph"],
            link_depth=link_depth,
            max_pages=max_pages,
            domains=(values["domains"] or "").replace(",", " ").split() or None,
            save=values["save"],
            mode=values["mode"] or "build-out",
            depth=int(values["depth"] or 0),
            project_uuid=current_project_uuid(request),
            created_by=_user(request),
        )
    except ImportError as e:
        return fail(f"{e.name} isn't installed: run `uv sync --extra mining`.")
    except MiningUnavailable as e:
        return fail(str(e))
    except (*FORM_ERRORS, ValueError) as e:
        return fail(str(e))
    return redirect(request, f"/proposals/{proposal['uuid']}")


@router.post("/proposals/fusion")
async def create_fusion(request: Request, session: SessionDep):
    form = await request.form()
    subject = form.get("subject") or None
    try:
        proposal = proposal_api.propose_fusion(
            session,
            [subject] if subject else [],
            depth=int(form.get("depth") or 0),
            project_uuid=current_project_uuid(request),
            created_by=_user(request),
        )
    except (*FORM_ERRORS, ValueError) as e:
        return render(request, "proposal_error.html", status_code=422, error=str(e))
    return redirect(request, f"/proposals/{proposal['uuid']}")


#
# Reviewing
#


def _highlight(finding: dict) -> tuple[str, str, str]:
    """The snippet split around the matched text, to mark it."""
    snippet, text = finding.get("snippet") or "", finding.get("text") or ""
    at = snippet.find(text) if text else -1
    if at < 0:
        return snippet or text, "", ""
    return snippet[:at], text, snippet[at + len(text) :]


def _review_context(session: Session, uuid, message=None, error=None) -> dict:
    proposal = proposal_api.request_proposal(session, uuid)
    findings = proposal["findings"]
    documents = proposal["documents"]
    groups: dict[str, dict] = {}
    for item in proposal["items"]:
        p = item["payload"]
        group = p.get("group") or p.get("target") or p.get("keep") or {}
        key = group.get("uuid") or group.get("name") or ""
        entry = groups.setdefault(key, {"ref": group, "items": []})
        shown = []
        for i in item["finding_ids"][:SHOWN_FINDINGS]:
            finding = findings[i]
            shown.append(
                {
                    "finding": finding,
                    "parts": _highlight(finding),
                    "document": documents[finding.get("document", 0)]
                    if documents
                    else {},
                }
            )
        entry["items"].append(
            item
            | {
                "label": OPERATION_LABELS.get(item["operation"], item["operation"]),
                "evidence": shown,
                "more": max(0, len(item["finding_ids"]) - SHOWN_FINDINGS),
                "needs": [
                    e["item"]
                    for e in (p.get("from"), p.get("to"))
                    if isinstance(e, dict) and "item" in e
                ],
            }
        )
    subjects = api.request_elements_by_uuid(
        session, proposal["input"].get("subjects", [])
    )
    return {
        "proposal": proposal,
        "groups": list(groups.values()),
        "subjects": list(subjects.values()),
        "message": message,
        "error": error,
    }


def _review(request: Request, session: Session, uuid, message=None, error=None):
    """The review section for HTMX, or the whole page."""
    context = _review_context(session, uuid, message, error)
    if is_htmx(request):
        return render(request, "_proposal_review.html", **context)
    return render(request, "proposal.html", **context)


def _in_project(request: Request, session: Session, uuid: UUID) -> bool:
    try:
        proposal = proposal_api.request_proposal(session, uuid)
    except NotFoundError:
        return False
    project = current_project(request)
    return project is None or project["uuid"] == proposal["project_uuid"]


@router.get("/proposals/{uuid}")
def proposal(request: Request, session: SessionDep, uuid: UUID):
    if not _in_project(request, session, uuid):
        return not_found(request, "That proposal")
    return render(request, "proposal.html", **_review_context(session, uuid))


def _float(value) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except ValueError:
        return None


@router.post("/proposals/{uuid}/items")
async def set_items(request: Request, session: SessionDep, uuid: UUID):
    """Bulk: ``status``, with ``min_confidence``, ``max_confidence`` and
    ``where_status`` narrowing which items change."""
    if not _in_project(request, session, uuid):
        return not_found(request, "That proposal")
    form = await request.form()
    try:
        proposal_api.set_item_status(
            session,
            uuid,
            form.get("status") or "",
            min_confidence=_float(form.get("min_confidence")),
            max_confidence=_float(form.get("max_confidence")),
            where_status=form.get("where_status") or None,
        )
    except FORM_ERRORS as e:
        return _review(request, session, uuid, error=str(e))
    if is_htmx(request):
        return _review(request, session, uuid)
    return redirect(request, f"/proposals/{uuid}")


@router.post("/proposals/{uuid}/items/{position}")
async def set_item(request: Request, session: SessionDep, uuid: UUID, position: int):
    if not _in_project(request, session, uuid):
        return not_found(request, "That proposal")
    form = await request.form()
    try:
        proposal_api.set_item_status(
            session, uuid, form.get("status") or "", positions=[position]
        )
    except (*FORM_ERRORS, NotFoundError) as e:
        return _review(request, session, uuid, error=str(e))
    if is_htmx(request):
        return _review(request, session, uuid)
    return redirect(request, f"/proposals/{uuid}#item-{position}")


@router.post("/proposals/{uuid}/commit")
def commit(request: Request, session: SessionDep, uuid: UUID):
    if not _in_project(request, session, uuid):
        return not_found(request, "That proposal")
    before = proposal_api.request_proposal(session, uuid)["counts"]["applied"]
    try:
        result = proposal_api.commit_proposal(session, uuid)
    except FORM_ERRORS as e:
        return _review(request, session, uuid, error=str(e))
    applied = result["counts"]["applied"] - before
    message = f"Committed {applied} change{'s' if applied != 1 else ''}."
    if is_htmx(request):
        return _review(request, session, uuid, message=message)
    return render(
        request, "proposal.html", **_review_context(session, uuid, message=message)
    )


@router.post("/proposals/{uuid}/delete")
def delete(request: Request, session: SessionDep, uuid: UUID):
    if not _in_project(request, session, uuid):
        return not_found(request, "That proposal")
    proposal_api.delete_proposal(session, uuid)
    return redirect(request, "/proposals")

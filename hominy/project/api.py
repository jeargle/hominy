"""CRUD functions for Project, plus adding and removing members."""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element, utcnow
from hominy.project import schemas
from hominy.project.models import GraphView, Project

#
# Project
#

PROJECT = base.Resource(
    Project,
    schemas.ProjectIn,
    schemas.ProjectRead,
    list_refs={
        "element_uuids": ("elements", Element),
    },
)


def create_project(session: Session, **values) -> dict:
    """Create a Project; keyword arguments are the fields of ``ProjectIn``."""
    return base.create(session, PROJECT, values)


def request_project(session: Session, uuid: UUID | str) -> dict:
    return base.request_one(session, PROJECT, uuid)


def request_projects(
    session: Session, q: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict]:
    """List Project records; ``q`` filters by a substring of the name."""
    return base.request_many(session, PROJECT, q=q, limit=limit, offset=offset)


def update_project(session: Session, uuid: UUID | str, **values) -> dict:
    """Update only the given fields of a Project."""
    return base.update(session, PROJECT, uuid, values)


def delete_project(session: Session, uuid: UUID | str) -> None:
    """Delete an empty Project. A project that still has members can't be
    deleted: delete its elements (or move them to another project) first."""
    project = base.get_element(session, Project, uuid)
    if project.elements:
        raise base.ProjectRuleError(
            f"project {project.name!r} still has {len(project.elements)} "
            "elements; it can only be deleted once it's empty"
        )
    base.delete(session, PROJECT, uuid)


def add_members(project: Project, elements: Iterable[Element]) -> None:
    """Add ORM elements to a project, skipping ones already in it (no commit).
    Projects and relationships can't be members."""
    for element in elements:
        if element.type in base.NOT_MEMBERS:
            raise base.ProjectRuleError(f"a {element.type} can't be a project member")
        if element not in project.elements:
            project.elements.append(element)


def add_to_project(
    session: Session, project_uuid: UUID | str, *element_uuids: UUID | str
) -> dict:
    """Add elements to a Project (already-present ones are skipped)."""
    project = base.get_element(session, Project, project_uuid)
    add_members(project, [base.get_element(session, Element, u) for u in element_uuids])
    base.save(session, None, project)
    return PROJECT.as_dict(project)


def remove_from_project(
    session: Session, project_uuid: UUID | str, *element_uuids: UUID | str
) -> dict:
    """Remove elements from a Project (ones not in it are skipped).

    Refused (``ProjectRuleError``) if an element would be left in no project,
    which means deleting it instead, or if it's still linked to something
    that's only in this project."""
    project = base.get_element(session, Project, project_uuid)
    removed = []
    for uuid in element_uuids:
        element = base.get_element(session, Element, uuid)
        if element in project.elements:
            project.elements.remove(element)
            removed.append(element)
    base.save(session, None, *removed)
    return PROJECT.as_dict(project)


#
# Saved graph views (#55)
#


def _view_row(
    session: Session, project_uuid: UUID | str, uuid: UUID | str
) -> GraphView:
    project = base.get_element(session, Project, project_uuid)
    view = session.scalar(
        select(GraphView).where(
            GraphView.uuid == UUID(str(uuid)), GraphView.project_id == project.id
        )
    )
    if view is None:
        raise base.NotFoundError(f"graph view {uuid} not found in this project")
    return view


def _view_dict(view: GraphView, full: bool = True) -> dict:
    # A center that has since left the project falls back to the project.
    center = view.center
    if center is None or view.project not in center.projects:
        center = view.project
    values = {
        "uuid": view.uuid,
        "project_uuid": view.project.uuid,
        "name": view.name,
        "center_uuid": center.uuid,
        "center_name": center.name,
        "depth": view.depth,
        "node_count": len(view.nodes),
        "created_at": view.created_at,
        "updated_at": view.updated_at,
    }
    if full:
        values |= {
            "settings": schemas.GraphViewSettings(**view.settings).model_dump(),
            "nodes": view.nodes,
            "edges": view.edges,
        }
    return values


def _clean_view_name(session: Session, project: Project, name, view=None) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise base.MissingFieldError("a graph view needs a name")
    if len(name) > 128:
        raise base.InvalidValueError("a view name is at most 128 characters")
    stmt = select(GraphView.id).where(
        GraphView.project_id == project.id,
        func.lower(GraphView.name) == name.lower(),
    )
    if view is not None:
        stmt = stmt.where(GraphView.id != view.id)
    clash = session.scalar(stmt)
    if clash is not None:
        raise base.DuplicateError(
            f"this project already has a graph view named {name!r}"
        )
    return name


def _view_center(session: Session, project: Project, uuid) -> Element | None:
    """The element a view is centered on: None for the whole project."""
    if uuid is None or UUID(str(uuid)) == project.uuid:
        return None
    element = base._get_ref(session, Element, UUID(str(uuid)))
    if project not in element.projects:
        raise base.InvalidValueError(
            f"{element.type} {element.uuid} isn't in project {project.name!r}"
        )
    return element


def _json_list(items) -> list[dict]:
    """Nodes or edges (dicts or schema models) as JSON-ready dicts."""
    return [
        (i if isinstance(i, dict) else i.model_dump(mode="json")) for i in items or []
    ]


def _view_values(session: Session, project: Project, values: dict, view=None) -> dict:
    out = {}
    if "name" in values or view is None:
        out["name"] = _clean_view_name(session, project, values.get("name"), view)
    if "center_uuid" in values:
        out["center"] = _view_center(session, project, values["center_uuid"])
    if values.get("depth") is not None:
        depth = int(values["depth"])
        if not 1 <= depth <= 4:
            raise base.InvalidValueError("a view's depth is 1 to 4")
        out["depth"] = depth
    if values.get("settings") is not None:
        settings = values["settings"]
        if isinstance(settings, dict):
            settings = schemas.GraphViewSettings(**settings)
        out["settings"] = settings.model_dump(mode="json")
    for key, schema in (
        ("nodes", schemas.GraphViewNode),
        ("edges", schemas.GraphViewEdge),
    ):
        if values.get(key) is not None:
            items = [schema(**i) if isinstance(i, dict) else i for i in values[key]]
            out[key] = _json_list(items)
    return out


def request_graph_views(session: Session, project_uuid: UUID | str) -> list[dict]:
    """A project's saved graph views, by name, without their nodes and edges
    (``node_count`` says how many nodes each has)."""
    project = base.get_element(session, Project, project_uuid)
    return [_view_dict(v, full=False) for v in project.graph_views]


def request_graph_view(
    session: Session, project_uuid: UUID | str, uuid: UUID | str
) -> dict:
    """One saved graph view: ``name``, ``center_uuid`` (the project for the
    whole project's graph), ``depth``, ``settings`` (``hidden_types``,
    ``layout``, ``spacing``, ``edge_labels``), ``nodes`` (``uuid``, ``x``,
    ``y``, ``fixed``) and ``edges`` (``source``, ``target``, ``kind``,
    ``uuid``)."""
    return _view_dict(_view_row(session, project_uuid, uuid))


def create_graph_view(session: Session, project_uuid: UUID | str, **values) -> dict:
    """Save a graph view in a project; keyword arguments are the fields of
    ``GraphViewIn``, and ``name`` is required (and unique in the project,
    ignoring case)."""
    project = base.get_element(session, Project, project_uuid)
    view = GraphView(project=project, **_view_values(session, project, values))
    session.add(view)
    base.commit(session)
    return _view_dict(view)


def update_graph_view(
    session: Session, project_uuid: UUID | str, uuid: UUID | str, **values
) -> dict:
    """Rename a view, or save its graph again: only the given fields change."""
    view = _view_row(session, project_uuid, uuid)
    for key, value in _view_values(session, view.project, values, view).items():
        setattr(view, key, value)
    view.updated_at = utcnow()
    base.commit(session)
    return _view_dict(view)


def delete_graph_view(
    session: Session, project_uuid: UUID | str, uuid: UUID | str
) -> None:
    view = _view_row(session, project_uuid, uuid)
    view.project.graph_views.remove(view)
    session.delete(view)
    base.commit(session)

"""CRUD functions for Project, plus adding and removing members."""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element
from hominy.project import schemas
from hominy.project.models import Project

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

"""Keeping the raw file a document came from, as a DataFile.

Files are written under ``HOMINY_FILES_DIR`` (default ``files``, relative to
where you run hominy, like the database), at ``<sha256>/<file name>``, so the
same content is only stored once. The DataFile's ``path`` is that file."""

import hashlib
import os
import re
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session


def files_dir() -> Path:
    return Path(os.environ.get("HOMINY_FILES_DIR", "files"))


def safe_filename(name: str | None) -> str:
    """``name`` without folders or characters that are awkward in paths."""
    name = re.split(r"[/\\]", name or "")[-1]
    name = re.sub(r"[^\w.#@+-]+", "_", name).strip("._") or "file"
    return name[:200]


def save_datafile(
    session: Session,
    data: bytes,
    filename: str | None,
    *,
    project_uuids: list[UUID | str],
    element_uuids: list[UUID | str] = (),
    url: str | None = None,
    description: str | None = None,
) -> dict:
    """Write ``data`` to the files folder and return the DataFile for it,
    in the projects, linked to ``element_uuids``. A DataFile already in one
    of the projects with the same path (the same content and name) is reused,
    and added to the other projects and linked to the elements."""
    from hominy.datafile import api
    from hominy.datafile.models import DataFile
    from hominy.project.api import add_to_project

    name = safe_filename(filename)
    digest = hashlib.sha256(data).hexdigest()
    path = files_dir() / digest[:2] / digest / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)

    project_uuids = [str(p) for p in project_uuids]
    existing = session.scalars(select(DataFile).where(DataFile.path == str(path)))
    datafile = next(
        (d for d in existing if {str(p.uuid) for p in d.projects} & set(project_uuids)),
        None,
    )
    if datafile is None:
        result = api.create_datafile(
            session,
            name=name,
            path=str(path),
            url=url,
            description=description,
            project_uuids=project_uuids,
        )
        uuid = result["uuid"]
    else:
        uuid = datafile.uuid
        have = {str(p.uuid) for p in datafile.projects}
        for project in project_uuids:
            if project not in have:
                add_to_project(session, project, uuid)
    result = api.request_datafile(session, uuid)
    for element in element_uuids:
        result = api.link_element(session, uuid, element)
    return result

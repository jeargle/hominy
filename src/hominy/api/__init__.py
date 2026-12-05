"""REST API: /api/..."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from hominy import schemas
from hominy.api.resources import Resource, SessionDep, get_element, make_router
from hominy.models import (
    Account,
    DataFile,
    Element,
    Note,
    Organization,
    Person,
    Place,
    Webpage,
)

RESOURCES = [
    Resource(Place, "places", schemas.PlaceIn, schemas.PlaceRead),
    Resource(Webpage, "webpages", schemas.WebpageIn, schemas.WebpageRead),
    Resource(
        Organization,
        "organizations",
        schemas.OrganizationIn,
        schemas.OrganizationRead,
        refs={
            "webpage_uuid": ("webpage", Webpage),
            "user_webpage_uuid": ("user_webpage", Webpage),
        },
        list_refs={"place_uuids": ("places", Place)},
    ),
    Resource(
        Person,
        "people",
        schemas.PersonIn,
        schemas.PersonRead,
        list_refs={"place_uuids": ("places", Place)},
    ),
    Resource(
        Account,
        "accounts",
        schemas.AccountIn,
        schemas.AccountRead,
        refs={
            "person_uuid": ("person", Person),
            "organization_uuid": ("organization", Organization),
            "webpage_uuid": ("webpage", Webpage),
        },
    ),
    Resource(DataFile, "datafiles", schemas.DataFileIn, schemas.DataFileRead),
]

router = APIRouter(prefix="/api")
for resource in RESOURCES:
    router.include_router(make_router(resource))


# Any element, and the notes attached to it.

elements = APIRouter(prefix="/elements", tags=["elements"])


@elements.get("/{uuid}", response_model=schemas.ElementRead)
def get_any_element(uuid: UUID, session: SessionDep):
    """Get the common fields of any element, whatever its type."""
    return get_element(session, Element, uuid)


@elements.get("/{uuid}/notes", response_model=list[schemas.NoteRead])
def list_notes(uuid: UUID, session: SessionDep):
    return get_element(session, Element, uuid).notes


@elements.post(
    "/{uuid}/notes",
    response_model=schemas.NoteRead,
    status_code=status.HTTP_201_CREATED,
)
def create_note(uuid: UUID, body: schemas.NoteIn, session: SessionDep):
    note = get_element(session, Element, uuid).add_note(body.text)
    session.commit()
    return note


notes = APIRouter(prefix="/notes", tags=["notes"])


def _get_note(session, note_id: int) -> Note:
    note = session.get(Note, note_id)
    if note is None:
        raise HTTPException(404, f"Note {note_id} not found")
    return note


@notes.patch("/{note_id}", response_model=schemas.NoteRead)
def update_note(note_id: int, body: schemas.NoteIn, session: SessionDep):
    note = _get_note(session, note_id)
    note.text = body.text
    session.commit()
    return note


@notes.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: int, session: SessionDep):
    session.delete(_get_note(session, note_id))
    session.commit()


# Linking data files to elements.

datafile_links = APIRouter(prefix="/datafiles", tags=["datafiles"])


@datafile_links.put(
    "/{uuid}/elements/{element_uuid}", response_model=schemas.DataFileRead
)
def link_datafile(uuid: UUID, element_uuid: UUID, session: SessionDep):
    datafile = get_element(session, DataFile, uuid)
    element = get_element(session, Element, element_uuid)
    if element not in datafile.elements:
        datafile.elements.append(element)
    session.commit()
    return datafile


@datafile_links.delete(
    "/{uuid}/elements/{element_uuid}", response_model=schemas.DataFileRead
)
def unlink_datafile(uuid: UUID, element_uuid: UUID, session: SessionDep):
    datafile = get_element(session, DataFile, uuid)
    element = get_element(session, Element, element_uuid)
    if element in datafile.elements:
        datafile.elements.remove(element)
    session.commit()
    return datafile


router.include_router(elements)
router.include_router(notes)
router.include_router(datafile_links)

# hominy

Simple OSINT database for people, online accounts, and organizations.

hominy stores **people**, **organizations**, **places**, **webpages**, online
**accounts** and **data files**, plus free-text **notes** on any of them, in a
SQLite database behind a JSON API.

## Stack

- Python 3.12+, managed with [uv](https://docs.astral.sh/uv/)
- [FastAPI](https://fastapi.tiangolo.com/) for the API
- [SQLAlchemy 2.0](https://docs.sqlalchemy.org/) models, with
  [Alembic](https://alembic.sqlalchemy.org/) migrations
- SQLite
- pytest and ruff, run in GitHub Actions on every push and pull request

## Setup

Install uv (no Homebrew needed):

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then, from the repository root:

```sh
uv sync                        # creates .venv and installs Python 3.12 if needed
uv run alembic upgrade head    # creates/updates ./hominy.db
uv run hominy-seed             # optional: load a few sample records
uv run uvicorn hominy.main.app:app --reload
```

Open http://127.0.0.1:8000/docs for interactive API docs.

The database location comes from `HOMINY_DATABASE_URL`
(default `sqlite:///hominy.db`, relative to where you run the commands).

## Python API

Server-side scripts can use the same CRUD functions the web routes use. Each
takes a session first, commits its changes, and returns plain dicts:

```python
from hominy.main.db import SessionLocal
from hominy.main.api import create_note
from hominy.person.api import create_person, request_people, update_person

with SessionLocal() as session:
    jd = create_person(session, name="jd", fullname="Jane Doe")
    update_person(session, jd["uuid"], sex="f")
    create_note(session, jd["uuid"], "Found via forum signature")
    print(request_people(session, q="jd"))
```

Every type has `create_<x>`, `request_<x>`, `request_<plural>`, `update_<x>`
and `delete_<x>` (e.g. `create_place`, `request_organizations`,
`delete_account`). Missing records raise `hominy.main.api.NotFoundError`, and
references to missing or wrong-type elements raise `InvalidReferenceError`.

## HTTP API overview

Each element type has the same CRUD endpoints:

| Type          | Path                  |
|---------------|-----------------------|
| Person        | `/api/people`         |
| Organization  | `/api/organizations`  |
| Place         | `/api/places`         |
| Webpage       | `/api/webpages`       |
| Account       | `/api/accounts`       |
| DataFile      | `/api/datafiles`      |

- `GET /api/<type>?q=<name substring>&limit=&offset=` lists
- `POST /api/<type>` creates
- `GET`, `PATCH`, `DELETE /api/<type>/<uuid>` read, partially update, delete

Links between elements are given as UUIDs, e.g. `person_uuid` on an account or
`place_uuids` on a person.

Also:

- `GET /api/elements/<uuid>` returns any element's common fields
- `GET`/`POST /api/elements/<uuid>/notes` lists or adds notes;
  `PATCH`/`DELETE /api/notes/<id>` edits or removes one
- `PUT`/`DELETE /api/datafiles/<uuid>/elements/<element uuid>` links or unlinks
  a data file and an element

## Layout

Each entity type has its own package with `models.py` (SQLAlchemy),
`schemas.py` (Pydantic), `api.py` (Python CRUD functions) and `app.py`
(FastAPI routes, which are thin wrappers around `api.py`):

```
hominy/
  main/          app, database, Element and Note base models, shared API code
  person/        Person, PersonLink
  place/         Place
  organization/  Organization
  webpage/       Webpage, Account
  datafile/      DataFile
migrations/      Alembic migrations
test/            pytest suite
```

## Development

```sh
uv run pytest                  # tests
uv run ruff check .            # lint
uv run ruff format .           # format
```

After changing any `hominy/*/models.py`, create and review a migration:

```sh
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

A test checks that the migrations match the models, so CI fails if one is
missing.

## Roadmap

1. Modernized backend (this version) — #31
2. Data model rework for OSINT: relationships, identifiers, provenance,
   projects — #32
3. Server-rendered UI with Jinja and HTMX — #33

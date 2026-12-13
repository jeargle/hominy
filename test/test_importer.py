"""Importing Maigret and Sherlock results."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from hominy.importer.api import ImportFormatError, import_maigret, import_sherlock
from hominy.main.api import (
    MissingFieldError,
    NotFoundError,
    request_elements,
    request_sources,
)
from hominy.person.api import create_person
from hominy.project.api import create_project, request_project
from hominy.webpage.api import (
    create_platform,
    request_account,
    request_accounts,
    request_platforms,
)

DATA = Path(__file__).parent / "data"


def read(name: str) -> str:
    return (DATA / name).read_text()


def test_maigret_simple(session):
    case = create_project(session, name="case")
    jd = create_person(session, name="jd", project_uuids=[case["uuid"]])
    when = datetime(2026, 12, 1, tzinfo=UTC)
    result = import_maigret(
        session,
        read("maigret_simple.json"),
        project_uuid=case["uuid"],
        person_uuid=jd["uuid"],
        retrieved_at=when,
        confidence=0.7,
    )
    assert result["accounts_found"] == 2
    assert result["accounts_created"] == 2
    assert result["platforms_created"] == 2
    assert len(result["identifier_uuids"]) == 1

    github = request_account(session, result["account_uuids"][0])
    assert github["name"] == "jdoe"
    assert github["url"] == "https://github.com/jdoe"
    assert github["person_uuid"] == jd["uuid"]
    [source] = request_sources(session, github["uuid"])
    assert source["url"] == "https://github.com/jdoe"
    assert source["retrieved_at"] == when
    assert source["confidence"] == 0.7
    assert "Maigret" in source["description"]
    assert source["method"] == "import:maigret"
    assert "fullname=Jane Doe" in source["description"]

    platforms = {p["name"]: p for p in request_platforms(session)}
    assert platforms["GitHub"]["url"] == "https://www.github.com/"

    # accounts, platforms and the identifier all join the project
    members = request_project(session, case["uuid"])["element_uuids"]
    assert len(members) == 6  # with jd


def test_maigret_ndjson_reuses_existing_records(session, project):
    create_platform(
        session, name="github", url="https://github.com", project_uuids=[project]
    )
    import_maigret(session, read("maigret_simple.json"), project_uuid=project)
    result = import_maigret(session, read("maigret_ndjson.json"), project_uuid=project)
    assert result["accounts_found"] == 2
    assert result["accounts_created"] == 1  # Keybase is new, GitHub isn't
    assert result["platforms_created"] == 1
    assert sorted(p["name"] for p in request_platforms(session)) == [
        "Keybase",
        "Reddit",
        "github",  # matched case-insensitively, existing url kept
    ]
    github = request_accounts(session)[0]
    assert len(request_sources(session, github["uuid"])) == 2  # one per import

    # Another project gets its own platforms and accounts.
    other = create_project(session, name="other")["uuid"]
    result = import_maigret(session, read("maigret_simple.json"), project_uuid=other)
    assert result["accounts_created"] == 2
    assert result["platforms_created"] == 2
    assert len(request_elements(session, type="platform", project_uuid=other)) == 2


def test_import_needs_a_project(session):
    with pytest.raises(MissingFieldError):
        import_maigret(session, read("maigret_simple.json"))


def test_maigret_skips_unclaimed(session, project):
    report = '{"X": {"status": {"username": "a", "status": "Available"}}}'
    assert import_maigret(session, report, project_uuid=project)["accounts_found"] == 0


def test_sherlock_csv(session, project):
    result = import_sherlock(
        session, read("sherlock.csv").encode(), project_uuid=project
    )
    assert result["accounts_created"] == 2  # Pinterest was "Available"
    assert sorted(p["name"] for p in request_platforms(session)) == [
        "GitHub",
        "Reddit",
    ]


def test_sherlock_txt(session, project):
    with pytest.raises(ImportFormatError):
        import_sherlock(session, read("sherlock.txt"), project_uuid=project)
    result = import_sherlock(
        session, read("sherlock.txt"), username="jdoe", project_uuid=project
    )
    assert result["accounts_created"] == 2
    assert sorted(p["name"] for p in request_platforms(session)) == [
        "github.com",
        "reddit.com",
    ]
    assert len(request_elements(session, identifier="jdoe", type="account")) == 2


def test_bad_input(session, project):
    with pytest.raises(ImportFormatError):
        import_maigret(session, "not json", project_uuid=project)
    with pytest.raises(NotFoundError):
        import_maigret(
            session,
            read("maigret_simple.json"),
            project_uuid="00000000-0000-0000-0000-000000000000",
        )


def test_import_over_http(client):
    case = client.post("/api/projects", json={"name": "case"}).json()
    response = client.post(
        f"/api/import/maigret?project={case['uuid']}&confidence=0.5",
        content=read("maigret_simple.json"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["accounts_created"] == 2

    response = client.post(
        f"/api/import/sherlock?username=jdoe&project={case['uuid']}",
        content=read("sherlock.txt"),
    )
    assert response.json()["accounts_created"] == 2

    response = client.post(
        f"/api/import/sherlock?project={case['uuid']}", content=read("sherlock.txt")
    )
    assert response.status_code == 422
    response = client.post(
        "/api/import/sherlock?username=jdoe", content=read("sherlock.txt")
    )
    assert response.status_code == 422  # no project
    response = client.post(
        f"/api/import/maigret?project={case['uuid']}"
        "&retrieved_at=2026-01-01T00:00:00",  # no timezone
        content=read("maigret_simple.json"),
    )
    assert response.status_code == 422

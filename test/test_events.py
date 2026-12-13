"""Events, partial dates and timelines (#59)."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from hominy.event.api import (
    create_event,
    delete_event,
    request_event,
    request_events,
    request_timeline,
    update_event,
)
from hominy.importer.api import import_dataset
from hominy.importer.examples import available
from hominy.main.api import InvalidValueError, request_graph
from hominy.main.dates import is_before, parse_partial_date, sort_key
from hominy.organization.api import create_organization
from hominy.person.api import create_person
from hominy.place.api import create_place
from hominy.relationship.api import create_relationship


@pytest.mark.parametrize(
    "value, expected",
    [
        ("1972", "1972"),
        ("1972-06", "1972-06"),
        (" 1972-06-17 ", "1972-06-17"),
        ("1972-06-17 02:30", "1972-06-17T02:30"),
        ("1972-06-17T02:30:05", "1972-06-17T02:30:05"),
        ("1972-06-17T02:30Z", "1972-06-17T02:30Z"),
        ("1972-06-17T01:30+02:00", "1972-06-16T23:30Z"),
        ("1972-06-17T01:30-0500", "1972-06-17T06:30Z"),
        (date(1972, 6, 17), "1972-06-17"),
        (datetime(1972, 6, 17, 2, 30, tzinfo=UTC), "1972-06-17T02:30:00Z"),
        ("", None),
        (None, None),
    ],
)
def test_parse_partial_date(value, expected):
    assert parse_partial_date(value) == expected


@pytest.mark.parametrize(
    "value", ["72", "June 1972", "1972-13", "1972-02-30", "1972-06-17T25:00", "1972/06"]
)
def test_bad_partial_dates(value):
    with pytest.raises(ValueError):
        parse_partial_date(value)


def test_partial_date_order():
    assert sorted(["1974", None, "1972-06-17", "1972", "1972-06"], key=sort_key) == [
        "1972",
        "1972-06",
        "1972-06-17",
        "1974",
        None,
    ]
    assert is_before("1972", "1973-01")
    # Compared only to the precision both have.
    assert not is_before("1972-06", "1972")
    assert not is_before("1972", "1972-06")
    assert is_before("1972-06-17T02:30", "1972-06-17T03:00Z")


def test_event_crud(session, project):
    ev = create_event(
        session, project_uuids=[project], name="Break-in", start="1972-06-17 02:30"
    )
    assert ev["type"] == "event"
    assert ev["start"] == "1972-06-17T02:30"
    assert ev["end"] is None
    assert ev["approximate"] is False

    ev = update_event(
        session, ev["uuid"], start="1972", end="1974-08", approximate=True
    )
    assert (ev["start"], ev["end"], ev["approximate"]) == ("1972", "1974-08", True)
    assert request_event(session, ev["uuid"])["end"] == "1974-08"
    assert [e["name"] for e in request_events(session, q="break")] == ["Break-in"]
    assert update_event(session, ev["uuid"], approximate=None)["approximate"] is False

    # No dates at all is fine: unknown.
    create_event(session, project_uuids=[project], name="Sometime")

    delete_event(session, ev["uuid"])
    assert request_events(session, q="break") == []


def test_event_date_rules(session, project):
    with pytest.raises(InvalidValueError, match="before start"):
        create_event(session, project_uuids=[project], start="1974", end="1972-06")
    with pytest.raises(InvalidValueError, match="needs a start"):
        create_event(session, project_uuids=[project], end="1972")
    with pytest.raises(ValidationError, match="not a real date"):
        create_event(session, project_uuids=[project], start="1972-02-30")
    ev = create_event(session, project_uuids=[project], start="1972", end="1974")
    with pytest.raises(InvalidValueError, match="before start"):
        update_event(session, ev["uuid"], start="1975")
    # Same year at different precision isn't "before".
    assert update_event(session, ev["uuid"], end="1972-12")["end"] == "1972-12"


def test_event_relationship_kinds(session, project):
    p = [project]
    jd = create_person(session, project_uuids=p, name="jd")
    acme = create_organization(session, project_uuids=p, name="acme")
    place = create_place(session, project_uuids=p, name="office")
    ev = create_event(session, project_uuids=p, name="meeting", start="2020-01")
    for a, kind, b in [
        (jd, "attended", ev),
        (acme, "organized", ev),
        (ev, "occurred_at", place),
        (ev, "related_to", jd),
    ]:
        create_relationship(session, from_uuid=a["uuid"], kind=kind, to_uuid=b["uuid"])
    with pytest.raises(InvalidValueError, match="attended goes from a person"):
        create_relationship(
            session, from_uuid=ev["uuid"], kind="attended", to_uuid=jd["uuid"]
        )
    with pytest.raises(InvalidValueError):
        create_relationship(
            session, from_uuid=acme["uuid"], kind="owns", to_uuid=ev["uuid"]
        )
    # Events are graph nodes like any other element.
    graph = request_graph(session, jd["uuid"])
    assert ev["uuid"] in {n["uuid"] for n in graph["nodes"]}


@pytest.fixture
def timeline_data(session, project):
    p = [project]
    jd = create_person(session, project_uuids=p, name="jd")
    later = create_event(session, project_uuids=p, name="later", start="1980-05")
    earlier = create_event(session, project_uuids=p, name="earlier", start="1972")
    exact = create_event(session, project_uuids=p, name="exact", start="1972-06-17")
    undated = create_event(session, project_uuids=p, name="undated")
    create_event(session, project_uuids=p, name="unlinked", start="1960")
    for ev, kind in [
        (later, "attended"),
        (earlier, "participated_in"),
        (earlier, "witnessed"),
        (exact, "attended"),
        (undated, "attended"),
    ]:
        create_relationship(
            session, from_uuid=jd["uuid"], kind=kind, to_uuid=ev["uuid"]
        )
    # Links pointing the other way count too.
    create_relationship(
        session, from_uuid=later["uuid"], kind="related_to", to_uuid=jd["uuid"]
    )
    return {"jd": jd, "earlier": earlier}


def test_timeline(session, timeline_data):
    timeline = request_timeline(session, timeline_data["jd"]["uuid"])
    assert [(e["name"], e["kinds"]) for e in timeline] == [
        ("earlier", ["participated_in", "witnessed"]),
        ("exact", ["attended"]),
        ("later", ["attended", "related_to"]),
        ("undated", ["attended"]),
    ]


def test_timeline_api(client, timeline_data):
    response = client.get(f"/api/elements/{timeline_data['jd']['uuid']}/timeline")
    assert response.status_code == 200
    assert [e["name"] for e in response.json()][:2] == ["earlier", "exact"]
    assert response.json()[0]["kinds"] == ["participated_in", "witnessed"]


def test_event_api(client, project):
    response = client.post(
        "/api/events",
        json={"name": "x", "start": "1972-06", "project_uuids": [str(project)]},
    )
    assert response.status_code == 201, response.text
    assert response.json()["start"] == "1972-06"
    response = client.post(
        "/api/events", json={"start": "June", "project_uuids": [str(project)]}
    )
    assert response.status_code == 422


def test_timeline_on_detail_pages(client, session, timeline_data):
    page = client.get(f"/people/{timeline_data['jd']['uuid']}").text
    assert 'id="timeline"' in page
    assert page.index(">earlier<") < page.index(">exact<") < page.index(">undated<")
    assert "date unknown" in page
    assert "participated_in, witnessed" in page
    # Events themselves have no timeline section, just relationships.
    page = client.get(f"/events/{timeline_data['earlier']['uuid']}").text
    assert 'id="timeline"' not in page
    assert 'id="relationships"' in page


def test_create_and_edit_event_in_ui(client, session, project):
    form = client.get("/events/new").text
    assert 'type="checkbox" id="f-approximate" name="approximate"' in form
    response = client.post(
        "/events/new",
        data={
            "name": "wedding",
            "start": "1956-06",
            "end": "",
            "approximate": "on",
            "project_uuids": str(project),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    [ev] = request_events(session, q="wedding")
    assert (ev["start"], ev["end"], ev["approximate"]) == ("1956-06", None, True)
    page = client.get(f"/events/{ev['uuid']}").text
    assert "<dt>Approximate</dt>" in page

    url = f"/events/{ev['uuid']}/edit"
    assert " checked" in client.get(url).text
    # Unticking sends nothing for the box.
    response = client.post(url, data={"name": "wedding", "start": "1956-06-02"})
    ev = request_event(session, ev["uuid"])
    assert (ev["start"], ev["approximate"]) == ("1956-06-02", False)
    assert "<dt>Approximate</dt>" not in client.get(f"/events/{ev['uuid']}").text

    response = client.post(url, data={"name": "wedding", "start": "1956-13"})
    assert "not a real date" in response.text


def test_watergate_events(session):
    ids = import_dataset(session, available()["watergate"].read_text())["elements"]
    breakin = request_event(session, ids["breakin"])
    assert breakin["start"] == "1972-06-17T02:30" and breakin["approximate"]
    timeline = request_timeline(session, ids["nixon"])
    names = [e["name"] for e in timeline]
    assert names == ["Saturday Night Massacre", "Nixon resigns"]
    scandal = request_timeline(session, ids["scandal"])
    assert scandal[0]["name"] == "Watergate break-in"
    assert scandal[0]["kinds"] == ["sub_event_of"]

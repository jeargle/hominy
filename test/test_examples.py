"""The example data sets in examples/ and the data set loader."""

import json

import pytest

from hominy.identifier.api import request_identifiers
from hominy.importer.api import import_dataset
from hominy.importer.examples import available, main
from hominy.main.api import (
    DuplicateError,
    InvalidReferenceError,
    InvalidValueError,
    find_project_rule_violations,
    request_element,
    request_graph,
    request_notes,
    request_sources,
)
from hominy.main.graph import NODE_TYPES
from hominy.person.api import request_people
from hominy.place.api import request_places
from hominy.project.api import request_project
from hominy.relationship.api import request_relationships
from hominy.webpage.api import request_account, request_accounts

EXAMPLES = available()


def test_examples_exist():
    assert {"family", "online", "company", "royals", "watergate"} <= set(EXAMPLES)


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_example_loads(session, name):
    data = json.loads(EXAMPLES[name].read_text())
    result = import_dataset(session, data)
    assert set(result["elements"]) == set(data["elements"])
    assert result["relationships"] == len(data["relationships"])
    project = request_project(session, result["project_uuid"])
    assert project["name"] == data["project"]["name"]
    # Identifiers made from account usernames join the project too.
    members = set(project["element_uuids"])
    assert set(result["elements"].values()) <= members
    extra = [request_element(session, u)["type"] for u in members]
    assert set(extra) - {"identifier"} <= {e["type"] for e in data["elements"].values()}
    # The project's graph shows every entity member, and the project isn't
    # a node; the raw graph shows every member.
    graph = request_graph(session, result["project_uuid"], max_nodes=1000)
    entities = {u for u in members if request_element(session, u)["type"] in NODE_TYPES}
    assert {n["uuid"] for n in graph["nodes"]} == entities
    raw = request_graph(session, result["project_uuid"], max_nodes=1000, raw=True)
    assert {n["uuid"] for n in raw["nodes"]} == members
    assert find_project_rule_violations(session) == []


def test_all_examples_load_together(session):
    for path in EXAMPLES.values():
        import_dataset(session, path.read_text())
    # Each project has its own copy of a shared place.
    assert len(request_places(session, q="Chicago, IL")) == 2
    assert find_project_rule_violations(session) == []


def test_family_details(session):
    result = import_dataset(session, EXAMPLES["family"].read_text())
    ids = result["elements"]
    dennis = ids["dennis"]
    marriages = request_relationships(session, element_uuid=dennis, kind="married_to")
    assert len(marriages) == 2
    first = next(m for m in marriages if m["to_uuid"] == ids["linda"])
    assert str(first["end_date"]) == "1994-03-15"
    children = request_relationships(session, element_uuid=dennis, kind="parent_of")
    assert {c["to_uuid"] for c in children if c["from_uuid"] == dennis} == {
        ids["kevin"],
        ids["megan"],
        ids["sofia"],
    }
    assert request_notes(session, ids["ruth"])[0]["text"].startswith("Maiden name")
    wedding = next(
        m
        for m in request_relationships(session, kind="married_to")
        if m["from_uuid"] == ids["walter"]
    )
    assert request_sources(session, wedding["uuid"])[0]["confidence"] == 0.9


def test_online_details(session):
    result = import_dataset(session, EXAMPLES["online"].read_text())
    ids = result["elements"]
    tess = request_people(session, q="Tess Moreland")[0]
    assert len(tess["account_uuids"]) == 10
    youtube = request_account(session, ids["tess_youtube"])
    assert youtube["name"] == "Tess Makes Things"
    assert youtube["url"] == "https://www.youtube.com/@tessmakesthings"
    # The same username on reddit, X and TikTok is one identifier.
    same = [
        a for a in request_accounts(session, limit=1000) if a["name"] == "tessmakes"
    ]
    assert len(same) == 3 and len({a["identifier_uuid"] for a in same}) == 1
    # Shared household email: both people use it.
    email = request_identifiers(session, q="moreland.ikeda")[0]
    users = request_relationships(session, element_uuid=email["uuid"], kind="uses")
    assert {r["from_uuid"] for r in users} == {ids["tess"], ids["daniel"]}
    throwaway = request_sources(session, ids["tess_reddit_throwaway"])[0]
    assert throwaway["confidence"] == 0.35
    assert throwaway["retrieved_at"].tzinfo is not None


def test_loading_twice_is_refused(session):
    text = EXAMPLES["company"].read_text()
    import_dataset(session, text)
    with pytest.raises(DuplicateError):
        import_dataset(session, text)


def test_dataset_errors(session):
    with pytest.raises(InvalidReferenceError):
        import_dataset(
            session,
            {
                "project": {"name": "bad ref"},
                "elements": {
                    "a": {"type": "account", "username": "x", "person": "nobody"}
                },
            },
        )
    with pytest.raises(InvalidValueError):
        import_dataset(
            session,
            {"project": {"name": "bad type"}, "elements": {"a": {"type": "spaceship"}}},
        )


def test_cli(engine, monkeypatch, capsys):
    from sqlalchemy.orm import sessionmaker

    import hominy.main.db as db

    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine))
    assert main([]) == 0
    assert "family" in capsys.readouterr().out
    assert main(["family"]) == 0
    assert "family:" in capsys.readouterr().out
    assert main(["family"]) == 1  # already loaded
    assert main(["nope"]) == 1


def test_cli_in_fresh_process(tmp_path):
    """The script has to load every model itself."""
    import os
    import subprocess
    import sys

    db = tmp_path / "ex.db"
    env = {**os.environ, "HOMINY_DATABASE_URL": f"sqlite:///{db}"}
    code = (
        "from hominy.main.db import engine\n"
        "from hominy.main.registry import Base\n"
        "Base.metadata.create_all(engine)\n"
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    done = subprocess.run(
        [sys.executable, "-m", "hominy.importer.examples", "online"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("online:")


def test_royals_and_watergate(session):
    royals = import_dataset(session, EXAMPLES["royals"].read_text())["elements"]
    children = request_relationships(
        session, element_uuid=royals["elizabeth2"], kind="parent_of"
    )
    assert len([c for c in children if c["from_uuid"] == royals["elizabeth2"]]) == 4
    watergate = import_dataset(session, EXAMPLES["watergate"].read_text())["elements"]
    arrested = request_relationships(
        session, element_uuid=watergate["watergate"], kind="arrested_at"
    )
    assert len(arrested) == 5
    # Every person cites a source.
    for data, ids in [("royals", royals), ("watergate", watergate)]:
        spec = json.loads(EXAMPLES[data].read_text())["elements"]
        for key, element in spec.items():
            if element["type"] == "person" and "url" in element:
                assert request_sources(session, ids[key]), key

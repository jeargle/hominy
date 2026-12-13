import sqlite3
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main.db import make_engine
from hominy.organization.models import Organization
from hominy.person.models import Person
from hominy.webpage.models import Account, Platform


def _config(db_path) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    config.attributes["configure_logger"] = False
    return config


def test_migrations_match_models(tmp_path):
    """Upgrading an empty DB to head must give exactly the models' schema."""
    config = _config(tmp_path / "m.db")
    command.upgrade(config, "head")
    command.check(config)  # raises if autogenerate would find changes
    command.downgrade(config, "base")


def _insert_element(db, id_, type_, name, url=None):
    db.execute(
        "INSERT INTO element (id, uuid, type, name, url, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
        (id_, uuid.uuid4().hex, type_, name, url),
    )


def test_phase1_data_is_carried_over(tmp_path):
    """Link tables, account webpages and account names move to the new model."""
    db_path = tmp_path / "m.db"
    config = _config(db_path)
    command.upgrade(config, "2d1c6bc30110")

    db = sqlite3.connect(db_path)
    for id_, type_, name, url in [
        (1, "person", "jd", None),
        (2, "person", "mom", None),
        (3, "place", "home", None),
        (4, "organization", "reddit", None),
        (5, "webpage", "reddit users", "https://www.reddit.com/u"),
        (6, "account", "jd_reddit", None),
        (7, "account", "jd_reddit", None),
    ]:
        _insert_element(db, id_, type_, name, url)
        if type_ == "account":
            continue
        db.execute(f"INSERT INTO {type_} (id) VALUES (?)", (id_,))
    db.execute("UPDATE organization SET user_webpage_id = 5 WHERE id = 4")
    db.executemany(
        "INSERT INTO account (id, person_id, webpage_id) VALUES (?, 1, ?)",
        [(6, 5), (7, None)],
    )
    db.execute("INSERT INTO person_place VALUES (1, 3)")
    db.execute("INSERT INTO organization_place VALUES (4, 3)")
    db.execute("INSERT INTO person_link VALUES (2, 1, 'Parent of')")
    db.commit()
    db.close()

    command.upgrade(config, "head")

    engine = make_engine(f"sqlite:///{db_path}")
    with Session(engine) as session:
        jd = session.get(Person, 1)
        assert sorted((r.kind, r.to_element.name) for r in jd.outgoing) == [
            ("located_at", "home")
        ]
        assert [(r.kind, r.from_element.name) for r in jd.incoming] == [
            ("parent_of", "mom")
        ]
        reddit = session.get(Organization, 4)
        assert [r.to_element.name for r in reddit.outgoing] == ["home"]

        [platform] = session.scalars(select(Platform)).all()
        assert (platform.name, platform.url) == (
            "reddit users",
            "https://www.reddit.com/u",
        )
        assert platform.organization is reddit

        with_page, without_page = session.get(Account, 6), session.get(Account, 7)
        assert with_page.platform is platform
        assert without_page.platform is None
        assert with_page.identifier is without_page.identifier  # shared username
        assert (with_page.identifier.kind, with_page.identifier.value) == (
            "username",
            "jd_reddit",
        )
    engine.dispose()

    command.downgrade(config, "2d1c6bc30110")
    db = sqlite3.connect(db_path)
    assert db.execute("SELECT * FROM person_place").fetchall() == [(1, 3)]
    assert db.execute("SELECT * FROM organization_place").fetchall() == [(4, 3)]
    assert db.execute("SELECT * FROM person_link").fetchall() == [(2, 1, "parent_of")]
    types = {t for (t,) in db.execute("SELECT DISTINCT type FROM element")}
    assert types == {"person", "place", "organization", "webpage", "account"}
    db.close()


def test_orphans_go_to_miscellaneous(tmp_path, caplog):
    """Elements in no project join "Miscellaneous"; bad links are reported."""
    db_path = tmp_path / "m.db"
    config = _config(db_path)
    command.upgrade(config, "b998a0e3e73b")

    db = sqlite3.connect(db_path)
    for id_, type_, name in [
        (1, "person", "jd"),
        (2, "person", "mom"),
        (3, "project", "case"),
        (4, "relationship", None),
        (5, "identifier", "a@b.c"),
        (6, "identifier", "x@y.z"),
    ]:
        _insert_element(db, id_, type_, name)
        if type_ in ("person", "project"):
            db.execute(f"INSERT INTO {type_} (id) VALUES (?)", (id_,))
    db.execute(
        "INSERT INTO relationship (id, from_id, to_id, kind)"
        " VALUES (4, 1, 2, 'parent_of')"
    )
    db.executemany(
        "INSERT INTO identifier (id, kind, value) VALUES (?, 'email', ?)",
        [(5, "a@b.c"), (6, "x@y.z")],
    )
    db.execute("INSERT INTO project_element VALUES (3, 1)")
    db.commit()
    db.close()

    with caplog.at_level("WARNING"):
        command.upgrade(config, "head")
    assert "person 'jd' and person 'mom' are linked (parent_of)" in caplog.text

    db = sqlite3.connect(db_path)
    [(misc,)] = db.execute(
        "SELECT id FROM element WHERE type = 'project' AND name = 'Miscellaneous'"
    ).fetchall()
    members = db.execute(
        "SELECT element_id FROM project_element WHERE project_id = ?", (misc,)
    ).fetchall()
    assert sorted(members) == [(2,), (5,), (6,)]
    # The same identifier can now be in two projects.
    _insert_element(db, 100, "identifier", "a@b.c")
    db.execute(
        "INSERT INTO identifier (id, kind, value) VALUES (100, 'email', 'a@b.c')"
    )
    db.commit()
    db.close()

    with pytest.raises(RuntimeError, match="share a kind and value"):
        command.downgrade(config, "b998a0e3e73b")
    db = sqlite3.connect(db_path)
    db.execute("DELETE FROM identifier WHERE id = 100")
    db.commit()
    db.close()
    command.downgrade(config, "b998a0e3e73b")


def test_migration_downgrade_removes_events(tmp_path):
    db_path = tmp_path / "m.db"
    config = _config(db_path)
    command.upgrade(config, "head")
    db = sqlite3.connect(db_path)
    _insert_element(db, 1, "person", "jd")
    db.execute("INSERT INTO person (id) VALUES (1)")
    _insert_element(db, 2, "event", "meeting")
    db.execute("INSERT INTO event (id, start, approximate) VALUES (2, '1972', 0)")
    _insert_element(db, 3, "relationship", None)
    db.execute(
        "INSERT INTO relationship (id, from_id, to_id, kind)"
        " VALUES (3, 1, 2, 'attended')"
    )
    db.execute(
        "INSERT INTO note (element_id, text, created_at) VALUES (2, 'n', '2026-01-01')"
    )
    db.commit()
    db.close()

    command.downgrade(config, "94b83849c281")
    db = sqlite3.connect(db_path)
    assert db.execute("SELECT id, type FROM element").fetchall() == [(1, "person")]
    assert db.execute("SELECT count(*) FROM relationship").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM note").fetchone() == (0,)
    db.close()
    command.upgrade(config, "head")


def test_migration_warns_about_shadowed_kinds(tmp_path, caplog):
    db_path = tmp_path / "m.db"
    config = _config(db_path)
    command.upgrade(config, "94b83849c281")
    db = sqlite3.connect(db_path)
    db.execute(
        "INSERT INTO relationship_kind (name, from_types, to_types, undirected)"
        " VALUES ('attended', 'person', 'organization', 0)"
    )
    db.commit()
    db.close()
    with caplog.at_level("WARNING"):
        command.upgrade(config, "head")
    assert "custom relationship kind 'attended' is now built in" in caplog.text


def test_migration_sets_importer_source_method(tmp_path):
    db_path = tmp_path / "m.db"
    config = _config(db_path)
    command.upgrade(config, "5e7a1c9d2b40")
    db = sqlite3.connect(db_path)
    _insert_element(db, 1, "person", "jd")
    db.execute("INSERT INTO person (id) VALUES (1)")
    db.executemany(
        "INSERT INTO source (id, element_id, description, created_at)"
        " VALUES (?, 1, ?, '2026-01-01')",
        [
            (1, "Found by Maigret (fullname=JD)"),
            (2, "Found by Sherlock"),
            (3, "From the newspaper"),
        ],
    )
    db.commit()
    db.close()

    command.upgrade(config, "head")
    db = sqlite3.connect(db_path)
    rows = db.execute("SELECT id, method, quote FROM source ORDER BY id").fetchall()
    assert rows == [
        (1, "import:maigret", None),
        (2, "import:sherlock", None),
        (3, None, None),
    ]
    db.close()
    command.downgrade(config, "5e7a1c9d2b40")

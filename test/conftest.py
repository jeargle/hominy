import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from hominy.main.app import app
from hominy.main.db import get_session, make_engine
from hominy.main.registry import Base
from hominy.user.api import ADMIN_USERNAME, hash_password, start_login
from hominy.user.models import User
from hominy.user.web import COOKIE


@pytest.fixture
def engine():
    engine = make_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine, expire_on_commit=False) as session:
        yield session


#: The password of the test users (hashed once, since scrypt is slow).
PASSWORD = "correct horse"
_PASSWORD_HASH = hash_password(PASSWORD)


def add_user(session, username, is_admin=False) -> dict:
    """A user with password ``PASSWORD``."""
    user = User(username=username, password_hash=_PASSWORD_HASH, is_admin=is_admin)
    session.add(user)
    session.commit()
    return {"id": user.id, "username": username, "is_admin": is_admin}


@pytest.fixture
def anon_client(engine):
    """A client that isn't logged in."""
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def admin(session):
    return add_user(session, ADMIN_USERNAME, is_admin=True)


@pytest.fixture
def client(anon_client, session, admin):
    """A client logged in as the admin."""
    anon_client.cookies.set(COOKIE, start_login(session, admin["id"]))
    return anon_client


@pytest.fixture
def project(session):
    """The UUID of a project for test elements to go in."""
    from hominy.project.api import create_project

    return create_project(session, name="test project")["uuid"]

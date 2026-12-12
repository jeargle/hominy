"""User accounts, logging in and out, and access to pages and the API."""

import base64
import io
from datetime import timedelta

import pytest
from conftest import PASSWORD, add_user

from hominy.main.api import DuplicateError, InvalidValueError, NotFoundError
from hominy.user import api, cli
from hominy.user.models import LoginSession
from hominy.user.web import COOKIE, safe_next

HX = {"HX-Request": "true"}


def basic(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def login(client, username, password=PASSWORD, next="/"):
    return client.post(
        "/login",
        data={"username": username, "password": password, "next": next},
        follow_redirects=False,
    )


#
# Python API
#


def test_password_hashing():
    stored = api.hash_password("s3cret pass")
    assert stored.startswith("scrypt$")
    assert "s3cret" not in stored
    assert api.verify_password("s3cret pass", stored)
    assert not api.verify_password("s3cret pasS", stored)
    assert not api.verify_password("x", "garbage")
    assert api.hash_password("s3cret pass") != stored  # salted


def test_create_user_rules(session):
    user = api.create_user(session, "  Jane.Doe ", "longenough")
    assert user["username"] == "jane.doe"
    assert not user["is_admin"]
    with pytest.raises(DuplicateError):
        api.create_user(session, "JANE.DOE", "longenough")
    with pytest.raises(InvalidValueError, match="8 characters"):
        api.create_user(session, "bob", "short")
    for bad in ["", "-bob", "bob smith", "bob/1", "x" * 65]:
        with pytest.raises(InvalidValueError, match="Usernames"):
            api.create_user(session, bad, "longenough")


def test_authenticate(session):
    api.create_user(session, "bob", "longenough")
    assert api.authenticate(session, "Bob", "longenough")["username"] == "bob"
    assert api.authenticate(session, "bob", "wrong password") is None
    assert api.authenticate(session, "nobody", "longenough") is None


def test_admin_password_creates_then_changes_admin(session):
    admin = api.set_admin_password(session, "first password")
    assert admin == api.request_user_by_name(session, "admin")
    assert admin["is_admin"]
    token = api.start_login(session, admin["id"])

    again = api.set_admin_password(session, "second password")
    assert again["id"] == admin["id"]
    assert len(api.request_users(session)) == 1
    assert api.authenticate(session, "admin", "second password")
    assert api.user_for_token(session, token) is None  # logged out
    with pytest.raises(InvalidValueError):
        api.set_admin_password(session, "short")


def test_admin_cant_be_deleted(session, admin):
    with pytest.raises(api.PermissionDeniedError):
        api.delete_user(session, admin["id"])
    bob = api.create_user(session, "bob", "longenough")
    token = api.start_login(session, bob["id"])
    api.delete_user(session, bob["id"])
    assert api.user_for_token(session, token) is None
    with pytest.raises(NotFoundError):
        api.request_user(session, bob["id"])
    assert [u["username"] for u in api.request_users(session)] == ["admin"]


def test_change_password_keeps_only_this_login(session):
    bob = add_user(session, "bob")
    here = api.start_login(session, bob["id"])
    elsewhere = api.start_login(session, bob["id"])
    with pytest.raises(api.PermissionDeniedError):
        api.change_password(session, bob["id"], "wrong", "new password", here)
    api.change_password(session, bob["id"], PASSWORD, "new password", here)
    assert api.user_for_token(session, here)["username"] == "bob"
    assert api.user_for_token(session, elsewhere) is None
    assert api.authenticate(session, "bob", "new password")


def test_set_password_logs_user_out(session):
    bob = add_user(session, "bob")
    token = api.start_login(session, bob["id"])
    api.set_password(session, bob["id"], "another password")
    assert api.user_for_token(session, token) is None
    assert api.authenticate(session, "bob", "another password")


def test_logins_expire_without_use(session, monkeypatch):
    monkeypatch.setenv("HOMINY_SESSION_MINUTES", "30")
    bob = add_user(session, "bob")
    token = api.start_login(session, bob["id"])
    login = session.query(LoginSession).one()
    assert login.token_hash != token  # only the hash is stored

    # Used 20 minutes ago: still good, and the clock restarts.
    login.last_seen_at -= timedelta(minutes=20)
    session.commit()
    assert api.user_for_token(session, token)["username"] == "bob"
    session.refresh(login)
    login.last_seen_at -= timedelta(minutes=29)
    session.commit()
    assert api.user_for_token(session, token)["username"] == "bob"

    # 31 minutes without a request: gone.
    session.refresh(login)
    login.last_seen_at -= timedelta(minutes=31)
    session.commit()
    assert api.user_for_token(session, token) is None
    assert session.query(LoginSession).count() == 0
    assert api.user_for_token(session, "made up") is None
    assert api.user_for_token(session, None) is None


def test_end_login(session):
    bob = add_user(session, "bob")
    token = api.start_login(session, bob["id"])
    api.end_login(session, token)
    assert api.user_for_token(session, token) is None


def test_cli_creates_admin(engine, monkeypatch, capsys):
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(cli, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr("sys.stdin", io.StringIO("cli password\n"))
    assert cli.main(["--password-stdin"]) == 0
    assert "Created the admin account" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO("newer password\n"))
    assert cli.main(["--password-stdin"]) == 0
    assert "Changed the password" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert cli.main(["--password-stdin"]) == 1


#
# Access
#


@pytest.mark.parametrize(
    "next_, expected",
    [
        ("/people?q=x", "/people?q=x"),
        ("//evil.example.com", "/"),
        ("https://evil.example.com/", "/"),
        ("/\\evil.example.com", "/"),
        ("", "/"),
    ],
)
def test_safe_next(next_, expected):
    assert safe_next(next_) == expected


def test_pages_need_login(anon_client, project):
    r = anon_client.get("/people?q=jd", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login?next=%2Fpeople%3Fq%3Djd"

    r = anon_client.get(f"/projects/{project}/people", follow_redirects=False)
    assert r.headers["location"] == f"/login?next=%2Fprojects%2F{project}%2Fpeople"

    r = anon_client.get(
        "/people/rows",
        headers={**HX, "HX-Current-URL": "http://testserver/places"},
        follow_redirects=False,
    )
    assert r.status_code == 401
    assert r.headers["HX-Redirect"] == "/login?next=%2Fplaces"

    for path in ["/users", "/account", "/"]:
        assert anon_client.get(path, follow_redirects=False).status_code == 303
    r = anon_client.post(
        f"/elements/{project}/notes", data={"text": "x"}, follow_redirects=False
    )
    assert r.status_code == 303


def test_api_needs_login(anon_client, session, project):
    for path in [
        "/api/people",
        f"/api/elements/{project}/graph",
        "/docs",
        "/openapi.json",
    ]:
        r = anon_client.get(path)
        assert r.status_code == 401, path
    r = anon_client.post("/api/projects", json={"name": "sneaky"})
    assert r.status_code == 401
    assert anon_client.get("/static/hominy.css").status_code == 200


def test_api_basic_auth(anon_client, session, admin):
    assert anon_client.get("/api/people", headers=basic("admin", PASSWORD)).json() == []
    for headers in [
        basic("admin", "wrong"),
        basic("nobody", PASSWORD),
        {"Authorization": "Basic !!!"},
        {"Authorization": "Bearer x"},
    ]:
        assert anon_client.get("/api/people", headers=headers).status_code == 401


def test_login_and_logout(anon_client, session, admin):
    page = anon_client.get("/login?next=/people")
    assert page.status_code == 200
    assert 'name="next" value="/people"' in page.text
    assert "hominy-admin" not in page.text  # there is an admin

    r = login(anon_client, "admin", "wrong")
    assert r.status_code == 401
    assert "Wrong username or password" in r.text
    assert COOKIE not in anon_client.cookies

    r = login(anon_client, "ADMIN", next="/people")
    assert r.status_code == 303
    assert r.headers["location"] == "/people"
    assert "httponly" in r.headers["set-cookie"].lower()
    home = anon_client.get("/")
    assert home.status_code == 200
    assert "Log out" in home.text
    assert 'href="/users"' in home.text
    assert anon_client.get("/api/people").status_code == 200
    assert anon_client.get("/docs").status_code == 200
    # Already logged in: the login page moves on.
    r = anon_client.get("/login?next=/places", follow_redirects=False)
    assert r.headers["location"] == "/places"

    r = anon_client.post("/logout", follow_redirects=False)
    assert r.headers["location"] == "/login"
    assert anon_client.get("/", follow_redirects=False).status_code == 303
    assert session.query(LoginSession).count() == 0


def test_login_rejects_offsite_next(anon_client, admin):
    r = login(anon_client, "admin", next="//evil.example.com")
    assert r.headers["location"] == "/"


def test_login_page_without_admin(anon_client):
    assert "uv run hominy-admin" in anon_client.get("/login").text


def test_users_page_is_admin_only(anon_client, session, admin):
    add_user(session, "bob")
    login(anon_client, "bob")
    home = anon_client.get("/")
    assert home.status_code == 200
    assert 'href="/users"' not in home.text
    assert ">bob<" in home.text
    assert anon_client.get("/users").status_code == 403
    assert (
        anon_client.post(
            "/users", data={"username": "eve", "password": "longenough"}
        ).status_code
        == 403
    )
    assert anon_client.post(f"/users/{admin['id']}/delete").status_code == 403
    assert [u["username"] for u in api.request_users(session)] == ["admin", "bob"]


def test_admin_manages_users(client, session, admin):
    page = client.get("/users")
    assert page.status_code == 200
    assert f"/users/{admin['id']}/delete" not in page.text

    r = client.post("/users", data={"username": "Bob", "password": "longenough"})
    assert "Added bob" in r.text
    bob = api.request_user_by_name(session, "bob")
    assert f"/users/{bob['id']}/delete" in r.text

    r = client.post("/users", data={"username": "bob", "password": "longenough"})
    assert r.status_code == 422
    assert "already a user" in r.text
    r = client.post("/users", data={"username": "eve", "password": "short"})
    assert r.status_code == 422

    r = client.post(f"/users/{bob['id']}/password", data={"password": "reset pass"})
    assert "new password for bob" in r.text
    assert api.authenticate(session, "bob", "reset pass")

    r = client.post(f"/users/{admin['id']}/delete")
    assert r.status_code == 422
    assert "can&#39;t be deleted" in r.text
    r = client.post(f"/users/{bob['id']}/delete")
    assert "Deleted bob" in r.text
    assert client.post("/users/999/delete").status_code == 422
    assert [u["username"] for u in api.request_users(session)] == ["admin"]


def test_change_own_password(anon_client, session, admin):
    add_user(session, "bob")
    login(anon_client, "bob")
    assert ">bob<" in anon_client.get("/account").text
    data = {"current": PASSWORD, "new": "brand new pw", "confirm": "brand new pX"}
    r = anon_client.post("/account/password", data=data)
    assert r.status_code == 422
    assert "match" in r.text
    data["confirm"] = "brand new pw"
    r = anon_client.post("/account/password", data={**data, "current": "nope"})
    assert "current password is wrong" in r.text
    r = anon_client.post("/account/password", data=data)
    assert "Password changed" in r.text
    assert anon_client.get("/").status_code == 200  # still logged in here
    assert api.authenticate(session, "bob", "brand new pw")

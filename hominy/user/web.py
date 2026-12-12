"""Login for the web UI and the API.

Every route outside ``public_router`` depends on ``require_user``: the user
logged in with the session cookie, or (for scripts) sending HTTP Basic
credentials. Without one, pages redirect to ``/login``, HTMX requests get an
``HX-Redirect`` there, and API requests get a 401.
"""

import binascii
from base64 import b64decode
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from hominy.main.api import DuplicateError, InvalidValueError, NotFoundError
from hominy.main.web import SessionDep
from hominy.user import api

COOKIE = "hominy_session"


class NotAuthenticated(Exception):
    """No valid login on the request."""


class NotAdmin(Exception):
    """A logged-in user who isn't the admin."""


def _basic_credentials(request: Request) -> tuple[str, str] | None:
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic" or not value:
        return None
    try:
        username, sep, password = b64decode(value).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return None
    return (username, password) if sep else None


def require_user(request: Request, session: SessionDep) -> dict:
    """Dependency: the logged-in user (also set as ``request.state.user``)."""
    user = api.user_for_token(session, request.cookies.get(COOKIE))
    if user is None and (creds := _basic_credentials(request)):
        user = api.authenticate(session, *creds)
    if user is None:
        raise NotAuthenticated()
    request.state.user = user
    return user


def require_admin(user: Annotated[dict, Depends(require_user)]) -> dict:
    if not user["is_admin"]:
        raise NotAdmin()
    return user


UserDep = Annotated[dict, Depends(require_user)]
AdminDep = Annotated[dict, Depends(require_admin)]


def _is_api(request: Request) -> bool:
    path = request.url.path
    return path.startswith("/api/") or path in ("/docs", "/openapi.json")


def safe_next(url: str | None) -> str:
    """Where to go after logging in: only paths on this site."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return "/"


def add_auth_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotAuthenticated)
    def _not_authenticated(request: Request, _exc: NotAuthenticated):
        if _is_api(request):
            return JSONResponse({"detail": "Not logged in"}, status_code=401)
        path = getattr(request.state, "original_path", None) or request.url.path
        if request.headers.get("HX-Request") == "true":
            # The page the HTMX request came from, not the fragment's URL.
            current = request.headers.get("HX-Current-URL", "")
            path = "/" + current.split("/", 3)[3] if current.count("/") >= 3 else "/"
        else:
            if request.url.query:
                path += "?" + request.url.query
        url = "/login?next=" + quote(safe_next(path), safe="")
        if request.headers.get("HX-Request") == "true":
            return Response(status_code=401, headers={"HX-Redirect": url})
        return RedirectResponse(url, status_code=303)

    @app.exception_handler(NotAdmin)
    def _not_admin(request: Request, _exc: NotAdmin):
        if _is_api(request):
            return JSONResponse({"detail": "Admin only"}, status_code=403)
        from hominy.ui.app import render

        return render(request, "forbidden.html", status_code=403)


#
# Pages
#


def _render(request: Request, name: str, status_code: int = 200, **context):
    from hominy.ui.app import render

    return render(request, name, status_code=status_code, **context)


def _set_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


#: Pages anyone can see: logging in and out.
public_router = APIRouter(include_in_schema=False)


@public_router.get("/login")
def login_page(request: Request, session: SessionDep, next: str = "/"):
    if api.user_for_token(session, request.cookies.get(COOKIE)):
        return RedirectResponse(safe_next(next), status_code=303)
    return _render(
        request,
        "login.html",
        next=safe_next(next),
        no_users=api.count_users(session) == 0,
    )


@public_router.post("/login")
def login(
    request: Request,
    session: SessionDep,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    user = api.authenticate(session, username, password)
    if user is None:
        return _render(
            request,
            "login.html",
            status_code=401,
            next=safe_next(next),
            username=username,
            error="Wrong username or password",
            no_users=api.count_users(session) == 0,
        )
    response = RedirectResponse(safe_next(next), status_code=303)
    _set_cookie(request, response, api.start_login(session, user["id"]))
    return response


@public_router.post("/logout")
def logout(request: Request, session: SessionDep):
    api.end_login(session, request.cookies.get(COOKIE))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response


#: Account pages, for logged-in users (the router is included with
#: ``require_user``).
router = APIRouter(include_in_schema=False)

FORM_ERRORS = (InvalidValueError, DuplicateError, NotFoundError)


@router.get("/account")
def account_page(request: Request, user: UserDep):
    return _render(request, "account.html", user=user)


@router.post("/account/password")
def change_password(
    request: Request,
    session: SessionDep,
    user: UserDep,
    current: Annotated[str, Form()] = "",
    new: Annotated[str, Form()] = "",
    confirm: Annotated[str, Form()] = "",
):
    try:
        if new != confirm:
            raise InvalidValueError("The new passwords don't match")
        api.change_password(
            session, user["id"], current, new, keep_token=request.cookies.get(COOKIE)
        )
    except FORM_ERRORS as e:
        return _render(request, "account.html", status_code=422, user=user, error=e)
    return _render(request, "account.html", user=user, message="Password changed")


def _users_page(request, session, status_code=200, **context):
    return _render(
        request,
        "users.html",
        status_code=status_code,
        users=api.request_users(session),
        **context,
    )


@router.get("/users")
def users_page(request: Request, session: SessionDep, _admin: AdminDep):
    return _users_page(request, session)


@router.post("/users")
def add_user(
    request: Request,
    session: SessionDep,
    _admin: AdminDep,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
):
    try:
        user = api.create_user(session, username, password)
    except FORM_ERRORS as e:
        return _users_page(
            request, session, status_code=422, error=e, username=username
        )
    return _users_page(request, session, message=f"Added {user['username']}")


@router.post("/users/{user_id}/password")
def reset_password(
    request: Request,
    session: SessionDep,
    _admin: AdminDep,
    user_id: int,
    password: Annotated[str, Form()] = "",
):
    try:
        user = api.set_password(session, user_id, password)
    except FORM_ERRORS as e:
        return _users_page(request, session, status_code=422, error=e)
    if user["is_admin"]:
        # Changing the admin's own password here logs this browser out too.
        return RedirectResponse("/login", status_code=303)
    return _users_page(
        request, session, message=f"Set a new password for {user['username']}"
    )


@router.post("/users/{user_id}/delete")
def delete_user(request: Request, session: SessionDep, _admin: AdminDep, user_id: int):
    try:
        user = api.request_user(session, user_id)
        api.delete_user(session, user_id)
    except FORM_ERRORS as e:
        return _users_page(request, session, status_code=422, error=e)
    return _users_page(request, session, message=f"Deleted {user['username']}")

"""User accounts, passwords and logins.

Passwords are hashed with scrypt (standard library). Each login is a random
token kept in a cookie; the database stores only its SHA-256, so a copy of
the database can't be used to log in. A login expires after
``HOMINY_SESSION_MINUTES`` without a request.

Like the other ``api.py`` modules, each function takes a session first,
commits its changes, and returns plain dicts.
"""

import hashlib
import hmac
import re
import secrets
from base64 import b64decode, b64encode
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from hominy.main.api import (
    DuplicateError,
    InvalidValueError,
    NotFoundError,
    commit,
)
from hominy.main.config import session_minutes
from hominy.main.models import utcnow
from hominy.user.models import LoginSession, User

ADMIN_USERNAME = "admin"
MIN_PASSWORD_LENGTH = 8
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
#: How often a login's last-seen time is written (not on every request).
TOUCH_INTERVAL = timedelta(minutes=1)

# scrypt cost: n=2**14, r=8, p=1 (about 16 MiB and a few tens of ms).
_N, _R, _P = 2**14, 8, 1


class PermissionDeniedError(InvalidValueError):
    """Something the rules don't allow, such as deleting the admin."""


#
# Passwords
#


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${b64encode(salt).decode()}${b64encode(key).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, key = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = b64decode(key)
        actual = hashlib.scrypt(
            password.encode(),
            salt=b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


# Checked against when the username doesn't exist, so a wrong username takes
# as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe())


def _check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidValueError(
            f"Passwords need at least {MIN_PASSWORD_LENGTH} characters"
        )


def normalize_username(username: str) -> str:
    return (username or "").strip().lower()


#
# Users
#


def _to_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "is_admin": user.is_admin,
        "created_at": user.created_at,
    }


def _get(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError(f"No user {user_id}")
    return user


def count_users(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(User)) or 0


def request_users(session: Session) -> list[dict]:
    """Every user, the admin first, then by username."""
    users = session.scalars(
        select(User).order_by(User.is_admin.desc(), User.username)
    ).all()
    return [_to_dict(u) for u in users]


def request_user(session: Session, user_id: int) -> dict:
    return _to_dict(_get(session, user_id))


def request_user_by_name(session: Session, username: str) -> dict:
    user = session.scalar(
        select(User).where(User.username == normalize_username(username))
    )
    if user is None:
        raise NotFoundError(f"No user {username!r}")
    return _to_dict(user)


def create_user(session: Session, username: str, password: str) -> dict:
    """Add a (non-admin) user. Usernames are lowercase letters, digits,
    ``.``, ``_`` and ``-``, and unique."""
    username = normalize_username(username)
    if not USERNAME_RE.match(username):
        raise InvalidValueError(
            "Usernames are 1 to 64 lowercase letters, digits, '.', '_' or '-',"
            " starting with a letter or digit"
        )
    _check_password_rules(password)
    if session.scalar(select(User.id).where(User.username == username)):
        raise DuplicateError(f"There is already a user {username!r}")
    user = User(username=username, password_hash=hash_password(password))
    session.add(user)
    commit(session)
    return _to_dict(user)


def set_admin_password(session: Session, password: str) -> dict:
    """Create the admin account with this password, or change its password
    (logging it out everywhere). Used by the ``hominy-admin`` command."""
    _check_password_rules(password)
    admin = session.scalar(select(User).where(User.is_admin))
    if admin is None:
        if session.scalar(select(User.id).where(User.username == ADMIN_USERNAME)):
            raise DuplicateError(f"A non-admin user is called {ADMIN_USERNAME!r}")
        admin = User(username=ADMIN_USERNAME, is_admin=True, password_hash="")
        session.add(admin)
    admin.password_hash = hash_password(password)
    session.flush()
    _end_logins(session, admin.id)
    commit(session)
    return _to_dict(admin)


def set_password(session: Session, user_id: int, password: str) -> dict:
    """Give a user a new password, and log them out everywhere."""
    _check_password_rules(password)
    user = _get(session, user_id)
    user.password_hash = hash_password(password)
    _end_logins(session, user.id)
    commit(session)
    return _to_dict(user)


def change_password(
    session: Session, user_id: int, current: str, new: str, keep_token: str = ""
) -> dict:
    """A user changing their own password. Their other logins end; the one
    with ``keep_token`` (the browser making the change) stays."""
    user = _get(session, user_id)
    if not verify_password(current, user.password_hash):
        raise PermissionDeniedError("The current password is wrong")
    _check_password_rules(new)
    user.password_hash = hash_password(new)
    _end_logins(session, user.id, keep=_token_hash(keep_token) if keep_token else None)
    commit(session)
    return _to_dict(user)


def delete_user(session: Session, user_id: int) -> None:
    """Delete a user and their logins. The admin can't be deleted."""
    user = _get(session, user_id)
    if user.is_admin:
        raise PermissionDeniedError("The admin account can't be deleted")
    session.delete(user)
    commit(session)


#
# Logins
#


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _end_logins(session: Session, user_id: int, keep: str | None = None) -> None:
    stmt = delete(LoginSession).where(LoginSession.user_id == user_id)
    if keep:
        stmt = stmt.where(LoginSession.token_hash != keep)
    session.execute(stmt)


def authenticate(session: Session, username: str, password: str) -> dict | None:
    """The user with this username and password, or None."""
    user = session.scalar(
        select(User).where(User.username == normalize_username(username))
    )
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return _to_dict(user)


def start_login(session: Session, user_id: int) -> str:
    """A new login for the user; returns the token for the cookie. Expired
    logins (of anyone) are cleared out at the same time."""
    _get(session, user_id)
    session.execute(
        delete(LoginSession).where(LoginSession.last_seen_at < _expiry_cutoff())
    )
    token = secrets.token_urlsafe(32)
    session.add(LoginSession(token_hash=_token_hash(token), user_id=user_id))
    commit(session)
    return token


def _expiry_cutoff():
    return utcnow() - timedelta(minutes=session_minutes())


def user_for_token(session: Session, token: str | None) -> dict | None:
    """The user logged in with this token, or None if it's unknown or
    expired. Using a login keeps it alive."""
    if not token:
        return None
    login = session.scalar(
        select(LoginSession).where(LoginSession.token_hash == _token_hash(token))
    )
    if login is None:
        return None
    now = utcnow()
    if login.last_seen_at < _expiry_cutoff():
        session.delete(login)
        commit(session)
        return None
    if now - login.last_seen_at >= TOUCH_INTERVAL:
        login.last_seen_at = now
        commit(session)
    return _to_dict(login.user)


def end_login(session: Session, token: str | None) -> None:
    """Log out the browser with this token."""
    if token:
        session.execute(
            delete(LoginSession).where(LoginSession.token_hash == _token_hash(token))
        )
        commit(session)

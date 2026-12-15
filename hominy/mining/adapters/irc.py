"""IRC logs: irssi, WeeChat and ZNC (and similar ``[time] <nick>`` logs).

Each message (or ``/me`` action) becomes one line of the document, spoken by
its nick, with an anchor giving the nick, the time, the channel and the line
of the log it came from. Joins, parts, quits, mode changes and other server
lines are left out. Actions are written as "nick waves", so the nick reads as
the subject of the sentence.

The format is detected from the first lines unless given. A log's date comes
from irssi's "Log opened" and "Day changed" lines, WeeChat's timestamps, a
date in ZNC's timestamps, or a date in the file name (``#chan_20240102.log``
or ``2024-01-02.log``); without one, times are just ``HH:MM``. The channel
comes from the file name unless given (``#hominy.log``,
``irc.libera.#hominy.weechatlog``).
"""

import re
from dataclasses import dataclass
from datetime import datetime

from hominy.mining.document import Anchor, Document

FORMATS = ("irssi", "weechat", "znc")

#: Channel-mode prefixes a nick may be written with: @op, +voice...
_MODES = "@+%&~!"

_TIME = r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?)"

_IRSSI_OPENED = re.compile(
    r"^--- Log opened \w{3} (?P<date>\w{3} +\d{1,2}) [\d:]+ (?P<year>\d{4})"
)
_IRSSI_DAY = re.compile(
    r"^--- Day changed \w{3} (?P<date>\w{3} +\d{1,2}) (?P<year>\d{4})"
)
_IRSSI_MESSAGE = re.compile(rf"^{_TIME} +<[ {_MODES}]?(?P<nick>[^>]+)> ?(?P<text>.*)$")
_IRSSI_ACTION = re.compile(rf"^{_TIME} +\* (?P<nick>\S+) (?P<text>.*)$")

_WEECHAT = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2})"
    r"\t(?P<prefix>[^\t]*)\t(?P<text>.*)$"
)
#: WeeChat prefixes of lines that aren't messages: joins, parts, network...
_WEECHAT_SERVER = {"-->", "<--", "--", "=!=", "<->", "-"}

_ZNC_STAMP = rf"^\[(?:(?P<date>\d{{4}}-\d{{2}}-\d{{2}})[ T])?{_TIME}\]"
_ZNC_MESSAGE = re.compile(rf"{_ZNC_STAMP} +<[{_MODES}]?(?P<nick>[^>]+)> ?(?P<text>.*)$")
_ZNC_ACTION = re.compile(rf"{_ZNC_STAMP} +\* (?P<nick>\S+) (?P<text>.*)$")
_ZNC_ANY = re.compile(rf"{_ZNC_STAMP} ")

_FILE_DATE = re.compile(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)")
_FILE_CHANNEL = re.compile(r"([#&][^\s/\\_.,]+)")


@dataclass
class Message:
    """One message of a log: the log's ``line`` (from 1), ``time`` (a
    partial date, or ``HH:MM`` without a date), ``nick``, ``text`` and
    whether it was an ``action`` (``/me``)."""

    line: int
    time: str | None
    nick: str
    text: str
    action: bool = False


def detect_format(text: str) -> str | None:
    """Which of ``FORMATS`` the log is in (None if no line looks like any)."""
    counts = dict.fromkeys(FORMATS, 0)
    lines = [line for line in text.splitlines() if line.strip()][:200]
    for line in lines:
        if _WEECHAT.match(line):
            counts["weechat"] += 1
        elif _ZNC_ANY.match(line):
            counts["znc"] += 1
        elif (
            _IRSSI_MESSAGE.match(line)
            or _IRSSI_ACTION.match(line)
            or line.startswith("--- ")
            or re.match(rf"^{_TIME} +-!- ", line)
        ):
            counts["irssi"] += 1
    best = max(FORMATS, key=lambda f: counts[f])
    return best if counts[best] else None


def file_date(filename: str | None) -> str | None:
    """A ``YYYY-MM-DD`` date in a log's file name."""
    if not filename:
        return None
    for m in _FILE_DATE.finditer(filename):
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3])).date().isoformat()
        except ValueError:
            continue
    return None


def file_channel(filename: str | None) -> str | None:
    """A channel name in a log's file or folder name."""
    if not filename:
        return None
    m = _FILE_CHANNEL.search(filename)
    return m[1] if m else None


def parse(text: str, format: str | None = None, date: str | None = None):
    """The messages in an IRC log. ``date`` (``YYYY-MM-DD``) is the day of a
    log whose lines don't say. Raises ``ValueError`` for an unknown format or
    a text that isn't an IRC log."""
    format = format or detect_format(text)
    if format is None:
        raise ValueError("not an IRC log (irssi, WeeChat or ZNC)")
    if format not in FORMATS:
        raise ValueError(f"unknown IRC log format {format!r}: use {', '.join(FORMATS)}")
    parser = {"irssi": _irssi, "weechat": _weechat, "znc": _znc}[format]
    return list(parser(text.splitlines(), date))


def _clean_nick(nick: str) -> str:
    return nick.strip().lstrip(_MODES).strip()


def _when(date: str | None, time: str) -> str:
    if len(time) < 5:
        time = "0" + time
    return f"{date}T{time}" if date else time


def _irssi(lines, date):
    for i, line in enumerate(lines, 1):
        m = _IRSSI_OPENED.match(line) or _IRSSI_DAY.match(line)
        if m:
            day = datetime.strptime(f"{m['date']} {m['year']}", "%b %d %Y")
            date = day.date().isoformat()
            continue
        m = _IRSSI_MESSAGE.match(line)
        action = m is None
        m = m or _IRSSI_ACTION.match(line)
        if m and m["text"].strip():
            yield Message(
                i, _when(date, m["time"]), _clean_nick(m["nick"]), m["text"], action
            )


def _weechat(lines, date):
    for i, line in enumerate(lines, 1):
        m = _WEECHAT.match(line)
        if m is None or not m["text"].strip():
            continue
        prefix = m["prefix"].strip()
        when = f"{m['date']}T{m['time']}"
        if prefix == "*":  # an action: "nick waves"
            nick, _, rest = m["text"].partition(" ")
            if rest.strip():
                yield Message(i, when, _clean_nick(nick), rest, True)
        elif prefix and prefix not in _WEECHAT_SERVER:
            yield Message(i, when, _clean_nick(prefix), m["text"])


def _znc(lines, date):
    for i, line in enumerate(lines, 1):
        m = _ZNC_MESSAGE.match(line)
        action = m is None
        m = m or _ZNC_ACTION.match(line)
        if m is None or m["nick"] == "**" or not m["text"].strip():
            continue  # "*** Joins: ..." and other server lines
        when = _when(m["date"] or date, m["time"])
        yield Message(i, when, _clean_nick(m["nick"]), m["text"], action)


def irc_document(
    text: str,
    *,
    format: str | None = None,
    channel: str | None = None,
    network: str | None = None,
    date: str | None = None,
    filename: str | None = None,
    **document_fields,
) -> Document:
    """A ``Document`` of an IRC log's messages, one per line, each anchored
    to its nick, time, channel and log line. ``channel`` and ``date``
    default to what the file name says. Other keyword arguments (``url``,
    ``retrieved_at``, ``datafile_uuid``) go to the ``Document``."""
    format = format or detect_format(text)
    date = date or file_date(filename)
    channel = channel or file_channel(filename)
    messages = parse(text, format, date)

    parts, anchors, offset = [], [], 0
    for n, message in enumerate(messages):
        line = " ".join(message.text.split())
        if message.action:
            line = f"{message.nick} {line}"
        anchors.append(
            Anchor(
                offset,
                speaker=message.nick,
                time=message.time,
                channel=channel if n == 0 else None,
                line=message.line,
            )
        )
        parts.append(line)
        offset += len(line) + 1

    info = {"irc_format": format, "messages": len(messages)}
    if network:
        info["network"] = network
    if channel:
        info["channel"] = channel
    return Document(
        "\n".join(parts),
        anchors=anchors,
        format="irc",
        title=channel or filename,
        info=info,
        sentence_per_line=True,
        **document_fields,
    )


def nick_key(nick: str) -> str:
    """A nick compared loosely: lowercased, without the ``_``, ``^`` or
    ``|away`` clients add when a nick is taken or its owner is away
    ("JDean_", "jdean|afk" and "@jdean" are all "jdean")."""
    nick = _clean_nick(nick).lower().split("|")[0]
    return nick.rstrip("_^`-") or nick


def speaker_accounts(
    session, nicks: list[str], project_uuids: list | None = None
) -> dict[str, list[dict]]:
    """The Accounts each nick may be: accounts whose username matches it
    loosely (see ``nick_key``), in the projects if given. Each is
    ``{"uuid", "name", "username", "platform", "owner"}``, ``platform`` and
    ``owner`` being ``{"uuid", "name"}`` or None."""
    from sqlalchemy import func, select
    from sqlalchemy.orm import aliased

    from hominy.identifier.models import Identifier as IdentifierModel
    from hominy.webpage.models import Account

    # Accounts and identifiers are both elements: alias one of them.
    Identifier = aliased(IdentifierModel, flat=True)

    keys = {nick_key(n): n for n in nicks}
    if not keys:
        return {}
    wanted = set(keys) | {n.lower() for n in nicks}
    query = (
        select(Account, Identifier)
        .join(Identifier, Account.identifier_id == Identifier.id)
        .where(Identifier.kind == "username")
    )
    # Usernames are compared as nick keys, so fetch the ones that could be.
    query = query.where(
        func.lower(Identifier.value).in_(wanted)
        | func.lower(func.rtrim(Identifier.value, "_^`-")).in_(wanted)
    )
    wanted_projects = {str(p) for p in project_uuids or []}
    result: dict[str, list[dict]] = {}
    for account, identifier in session.execute(query):
        nick = keys.get(nick_key(identifier.value))
        if nick is None:
            continue
        if wanted_projects and not wanted_projects & {
            str(p.uuid) for p in account.projects
        }:
            continue
        owner = account.person or account.organization
        result.setdefault(nick, []).append(
            {
                "uuid": str(account.uuid),
                "name": account.name,
                "username": identifier.value,
                "platform": _ref(account.platform),
                "owner": _ref(owner),
            }
        )
    return result


def _ref(element) -> dict | None:
    if element is None:
        return None
    return {"uuid": str(element.uuid), "name": element.name}

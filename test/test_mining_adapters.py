"""Source adapters for text mining (hominy.mining.adapters): IRC logs, web
pages, PDF and EPUB, and keeping the raw file as a DataFile. Tests that need
an optional library are skipped without the ``mining`` extra."""

import io
import json
from datetime import UTC, datetime

import pytest
from mining_files import make_epub, make_pdf

from hominy.mining.adapters import detect_format, load_document
from hominy.mining.adapters.irc import (
    detect_format as irc_format,
)
from hominy.mining.adapters.irc import (
    file_channel,
    file_date,
    irc_document,
    nick_key,
    parse,
)
from hominy.mining.document import Anchor, Document
from hominy.mining.subject import Subject

IRSSI = """\
--- Log opened Tue Jan 02 10:00:00 2024
10:00 -!- jdean [~jd@host] has joined #watergate
10:01 <@jdean> hi all, i work for the Acme Corporation now
10:02 < bob> jdean: congrats! did you leave the White House?
10:03  * jdean waves
10:04 -!- bob is now known as robert
--- Day changed Wed Jan 03 2024
09:00 <jdean_> my email is jd@example.com
"""
WEECHAT = (
    "2024-01-02 10:00:00\t-->\tjdean (~jd@host) has joined #watergate\n"
    "2024-01-02 10:01:00\t@jdean\thi all, i work for the Acme Corporation now\n"
    "2024-01-02 10:02:00\tbob\tjdean: congrats!\n"
    "2024-01-02 10:03:00\t *\tjdean waves\n"
    "2024-01-02 10:04:00\t--\tbob is now known as robert\n"
)
ZNC = """\
[10:00:00] *** Joins: jdean (~jd@host)
[10:01:00] <jdean> hi all, i work for the Acme Corporation now
[10:02:00] <+bob> jdean: congrats!
[10:03:00] * jdean waves
"""


#
# Documents and IRC logs (no optional libraries)
#


def test_document_anchor_lines_and_times():
    doc = Document(
        "one\ntwo\nthree",
        anchors=[
            Anchor(0, speaker="a", time="10:00", channel="#c", line=5),
            Anchor(8, speaker="b", time="10:02", line=9),
        ],
    )
    assert doc.locate(0) == {
        "line": 5,
        "speaker": "a",
        "time": "10:00",
        "channel": "#c",
    }
    assert doc.locate(4)["line"] == 6  # counts on from the anchor's line
    assert doc.locate(9) == {
        "line": 9,
        "speaker": "b",
        "time": "10:02",
        "channel": "#c",
    }
    assert doc.describe(9) == "channel #c, line 9, at 10:02, speaker b"
    assert doc.speakers() == ["a", "b"]
    assert doc.metadata()["speakers"] == ["a", "b"]


@pytest.mark.parametrize(
    "log,format", [(IRSSI, "irssi"), (WEECHAT, "weechat"), (ZNC, "znc")]
)
def test_irc_formats(log, format):
    assert irc_format(log) == format
    messages = parse(log)
    assert [(m.nick, m.action) for m in messages[:3]] == [
        ("jdean", False),
        ("bob", False),
        ("jdean", True),
    ]
    assert messages[0].text == "hi all, i work for the Acme Corporation now"
    assert messages[2].text == "waves"


def test_irc_document():
    doc = irc_document(IRSSI, filename="#watergate.log")
    assert doc.format == "irc" and doc.sentence_per_line
    assert doc.text.splitlines() == [
        "hi all, i work for the Acme Corporation now",
        "jdean: congrats! did you leave the White House?",
        "jdean waves",
        "my email is jd@example.com",
    ]
    assert doc.locate(0) == {
        "line": 3,
        "speaker": "jdean",
        "time": "2024-01-02T10:01",
        "channel": "#watergate",
    }
    last = doc.locate(doc.text.index("my email"))
    assert last["line"] == 8 and last["time"] == "2024-01-03T09:00"
    assert last["speaker"] == "jdean_"
    assert doc.info == {"irc_format": "irssi", "messages": 4, "channel": "#watergate"}

    znc = irc_document(ZNC, filename="#watergate_20240102.log", network="libera")
    assert znc.locate(0)["time"] == "2024-01-02T10:01:00"
    assert znc.info["network"] == "libera"
    with pytest.raises(ValueError, match="not an IRC log"):
        irc_document("just some text")


def test_irc_names():
    assert file_date("#chan_20240102.log") == "2024-01-02"
    assert file_date("logs/2024-01-02.log") == "2024-01-02"
    assert file_date("20241399.log") is None
    assert file_channel("irc.libera.#hominy.weechatlog") == "#hominy"
    assert file_channel("libera/#hominy/2024-01-02.log") == "#hominy"
    assert nick_key("@JDean_") == nick_key("jdean|afk") == "jdean"
    subject = Subject(["John Dean"], identifiers=[("username", "@JDean")])
    assert subject.speaks_as("jdean_") and not subject.speaks_as("bob")
    assert Subject(["John Dean"], nicks=["jd"]).speaks_as("JD")


def test_detect_format():
    assert detect_format(b"%PDF-1.4 ...") == "pdf"
    assert detect_format(b"<!DOCTYPE html><html>") == "html"
    assert detect_format(b"x", "page.htm") == "html"
    assert detect_format(b"x", content_type="application/pdf; q=1") == "pdf"
    assert detect_format(ZNC.encode()) == "irc"
    assert detect_format(b"plain words\nmore words") == "text"
    assert detect_format(b"plain words", "server.log") == "text"
    assert load_document(b"caf\xe9").text == "café"  # Windows-1252
    with pytest.raises(ValueError, match="unknown format"):
        load_document(b"x", "doc")


#
# With the optional libraries
#


@pytest.fixture(scope="module")
def nlp():
    pytest.importorskip("spacy")
    pytest.importorskip("dateparser")
    from hominy.mining.nlp import MiningUnavailable, load_nlp

    try:
        return load_nlp()
    except MiningUnavailable as e:
        pytest.skip(str(e))


DEAN = Subject(["John Dean"], uuid="dean", identifiers=[("username", "jdean")])


def test_mine_irc_speaker(nlp):
    from hominy.mining.extract import mine

    result = mine(irc_document(IRSSI, filename="#watergate.log"), DEAN, nlp=nlp)
    mentions = [
        (f["extractor"], f["text"], f["location"]["speaker"])
        for f in result["findings"]
        if f["type"] == "mention"
    ]
    assert mentions == [
        ("speaker", "i", "jdean"),
        ("nick", "jdean", "bob"),
        ("nick", "jdean", "jdean"),
        ("speaker", "my", "jdean_"),
    ]
    works = [
        f
        for f in result["findings"]
        if f["type"] == "relationship" and f["about"]["kind"] == "works_for"
    ]
    assert len(works) == 1
    assert works[0]["about"]["from"]["element_uuid"] == "dean"
    assert works[0]["about"]["to"]["name"] == "Acme Corporation"
    assert works[0]["location"]["line"] == 3

    # Bob's "I" isn't the subject; lines are sentences of their own.
    log = "[10:00] <bob> i work for Initech\n[10:01] <jdean> hello there"
    result = mine(irc_document(log), DEAN, nlp=nlp)
    assert not any(f["type"] == "relationship" for f in result["findings"])


def test_web_page():
    pytest.importorskip("trafilatura")
    html = (
        "<!DOCTYPE html><html><head><title>About Jane</title>"
        "<meta property='article:published_time' content='2024-03-05'>"
        "<meta name='author' content='Jane Roe'></head><body>"
        "<nav>Home | About | Contact</nav><article><h1>About me</h1>"
        "<p>Jane Roe works for the Acme Corporation in Springfield. She has "
        "been there since 2019 and leads the research team there.</p>"
        "<p>She married John Smith in 2015.</p></article>"
        "<footer>Copyright 2024</footer><script>var x = 1;</script></body></html>"
    )
    doc = load_document(html.encode(), url="https://jane.example/about")
    assert doc.format == "html" and doc.url == "https://jane.example/about"
    assert "Jane Roe works for the Acme Corporation" in doc.text
    assert "var x" not in doc.text and "Copyright" not in doc.text
    assert doc.info["author"] == "Jane Roe" and doc.info["date"] == "2024-03-05"
    assert doc.info["extractor"] == "trafilatura"

    tiny = load_document(b"<html><body><p>Hi <b>there</b></p><p>Bye</p></body></html>")
    assert tiny.text == "Hi there\nBye"


def test_fetch():
    pytest.importorskip("trafilatura")
    import httpx2

    from hominy.mining.adapters import fetch_document

    page = (
        b"<html><head><title>Acme</title></head><body><article><p>Acme "
        b"Corporation was founded by Jane Roe in Springfield in 1999, and it "
        b"makes anvils, rockets and other fine products for coyotes.</p>"
        b"</article></body></html>"
    )

    def handler(request):
        if request.url.path == "/old":
            return httpx2.Response(301, headers={"Location": "/about/"})
        if request.url.path == "/about/":
            return httpx2.Response(
                200, content=page, headers={"Content-Type": "text/html; charset=utf-8"}
            )
        if request.url.path == "/report":
            pdf = make_pdf([["Jane Roe founded Acme."]])
            return httpx2.Response(
                200, content=pdf, headers={"Content-Type": "application/pdf"}
            )
        return httpx2.Response(404)

    client = httpx2.Client(
        transport=httpx2.MockTransport(handler), follow_redirects=True
    )
    doc, fetched = fetch_document("https://acme.example/old", client=client)
    assert fetched.url == "https://acme.example/about/"
    assert fetched.filename == "about.html"
    assert doc.url == fetched.url and doc.retrieved_at == fetched.retrieved_at
    assert "founded by Jane Roe" in doc.text and doc.format == "html"

    pytest.importorskip("pypdf")
    doc, fetched = fetch_document("https://acme.example/report", client=client)
    assert doc.format == "pdf" and doc.text == "Jane Roe founded Acme."

    with pytest.raises(ValueError, match="404"):
        fetch_document("https://acme.example/missing", client=client)
    with pytest.raises(ValueError, match="http"):
        fetch_document("file:///etc/passwd", client=client)


def _labelled_pdf() -> bytes:
    from pypdf import PdfReader, PdfWriter

    pdf = make_pdf(
        [
            ["Preface by the editors."],
            ["John Dean worked for Richard Nixon. He was inves-", "tigated in 1973."],
        ]
    )
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.add_outline_item(title="Testimony", page_number=1)
    writer.add_metadata({"/Title": "Dean report", "/Author": "Sam Ervin"})
    writer.set_page_label(0, 0, style="/r")
    writer.set_page_label(1, 1, style="/D")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_pdf():
    pytest.importorskip("pypdf")
    doc = load_document(_labelled_pdf(), filename="report.pdf")
    assert doc.format == "pdf" and doc.title == "Dean report"
    assert doc.info == {"pages": 2, "author": "Sam Ervin"}
    assert "He was investigated in 1973." in doc.text  # hyphen joined
    assert doc.locate(0)["page"] == "i"
    where = doc.locate(doc.text.index("investigated"))
    assert where["page"] == "1" and where["chapter"] == "Testimony"

    plain = load_document(make_pdf([["a"], ["b"]]), filename="x.pdf")
    assert plain.title == "x.pdf" and plain.locate(2)["page"] == "2"
    with pytest.raises(ValueError, match="PDF"):
        load_document(b"%PDF-1.4 garbage")


def test_epub():
    pytest.importorskip("bs4")
    book = make_epub(
        "Blind Ambition",
        [
            ("Chapter One", "<h1>One</h1><p>John Dean <em>worked</em> for Nixon.</p>"),
            ("Chapter Two", "<p>Later.</p><script>x()</script>"),
        ],
    )
    doc = load_document(book)
    assert doc.format == "epub" and doc.title == "Blind Ambition"
    assert doc.text == "One\nJohn Dean worked for Nixon.\nLater."
    assert doc.locate(doc.text.index("Later"))["chapter"] == "Chapter Two"
    assert doc.info == {"chapters": 2, "authors": ["Jane Roe"], "language": "en"}

    ncx = load_document(make_epub("B", [("Part 1", "<p>x</p>")], nav=False))
    assert ncx.locate(0)["chapter"] == "Part 1"
    with pytest.raises(ValueError, match="EPUB"):
        load_document(b"PK\x03\x04 mimetypeapplication/epub+zip broken")


#
# DataFiles, the API and the CLI
#


def test_save_datafile(session, project, tmp_path, monkeypatch):
    from hominy.mining.store import save_datafile
    from hominy.person.api import create_person
    from hominy.project.api import create_project

    monkeypatch.setenv("HOMINY_FILES_DIR", str(tmp_path / "files"))
    jd = create_person(session, project_uuids=[project], name="John Dean")
    first = save_datafile(
        session,
        b"log",
        "../#watergate log.txt",
        project_uuids=[project],
        element_uuids=[jd["uuid"]],
    )
    assert first["name"] == "#watergate_log.txt"
    with open(first["path"], "rb") as f:
        assert f.read() == b"log"
    assert first["element_uuids"] == [jd["uuid"]]

    again = save_datafile(
        session, b"log", "#watergate log.txt", project_uuids=[project]
    )
    assert again["uuid"] == first["uuid"]
    other = create_project(session, name="other")["uuid"]
    elsewhere = save_datafile(
        session, b"log", "#watergate log.txt", project_uuids=[other]
    )
    assert elsewhere["uuid"] != first["uuid"]
    assert elsewhere["path"] == first["path"]


def test_speaker_accounts(session, project):
    from hominy.mining.adapters.irc import speaker_accounts
    from hominy.person.api import create_person
    from hominy.project.api import create_project
    from hominy.webpage.api import create_account, create_platform

    jd = create_person(session, project_uuids=[project], name="John Dean")
    libera = create_platform(session, project_uuids=[project], name="Libera.Chat")
    account = create_account(
        session,
        project_uuids=[project],
        platform_uuid=libera["uuid"],
        username="JDean",
        person_uuid=jd["uuid"],
    )
    found = speaker_accounts(session, ["jdean_", "bob"], [project])
    assert list(found) == ["jdean_"]
    assert found["jdean_"][0]["uuid"] == str(account["uuid"])
    assert found["jdean_"][0]["owner"]["name"] == "John Dean"
    assert found["jdean_"][0]["platform"]["name"] == "Libera.Chat"
    other = create_project(session, name="other")["uuid"]
    assert speaker_accounts(session, ["jdean"], [other]) == {}


def test_mine_api_files(nlp, client, session, project, tmp_path, monkeypatch):
    pytest.importorskip("pypdf")
    from hominy.datafile.api import request_datafile
    from hominy.person.api import create_person
    from hominy.webpage.api import create_account, create_platform

    monkeypatch.setenv("HOMINY_FILES_DIR", str(tmp_path / "files"))
    jd = create_person(
        session, project_uuids=[project], name="Dean", fullname="John Dean"
    )
    libera = create_platform(session, project_uuids=[project], name="Libera.Chat")
    create_account(
        session,
        project_uuids=[project],
        platform_uuid=libera["uuid"],
        username="jdean",
        person_uuid=jd["uuid"],
    )

    r = client.post(
        f"/api/mine?subject={jd['uuid']}&kind=works_for&save=true"
        "&filename=%23watergate_20240102.log",
        content=ZNC.encode(),
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document"]["format"] == "irc"
    assert body["speaker_accounts"]["jdean"][0]["username"] == "jdean"
    works = [f for f in body["findings"] if f["type"] == "relationship"]
    assert works[0]["about"]["to"]["name"] == "Acme Corporation"
    assert works[0]["location"]["channel"] == "#watergate"
    datafile = request_datafile(session, body["document"]["datafile_uuid"])
    assert datafile["name"] == "#watergate_20240102.log"
    assert jd["uuid"] in datafile["element_uuids"]

    r = client.post(
        f"/api/mine?subject={jd['uuid']}",
        content=_labelled_pdf(),
        headers={"Content-Type": "application/pdf"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document"]["title"] == "Dean report"
    mention = next(f for f in body["findings"] if f["type"] == "mention")
    assert mention["location"]["page"] == "1"

    r = client.post(
        f"/api/mine?subject={jd['uuid']}&format=pdf",
        content=b"not a pdf",
    )
    assert r.status_code == 422 and "PDF" in r.text
    r = client.post(f"/api/mine?subject={jd['uuid']}&fetch=true")
    assert r.status_code == 422 and "url" in r.text


def test_cli_files(nlp, tmp_path, capsys):
    from hominy.mining.cli import main

    log = tmp_path / "#watergate_20240102.log"
    log.write_text(ZNC.replace("jdean", "johnd"))
    code = main(
        ["--name", "John Dean", "--nick", "johnd", "--kind", "works_for", str(log)]
    )
    assert code == 0, capsys.readouterr().err
    result = json.loads(capsys.readouterr().out)
    assert result["document"]["format"] == "irc"
    assert result["document"]["speakers"] == ["johnd", "bob"]
    assert result["subject"]["nicks"] == ["johnd"]
    (claim,) = [c for c in result["claims"] if c["type"] == "relationship"]
    assert claim["about"]["to"]["name"] == "Acme Corporation"

    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(make_pdf([["John Dean worked for Richard Nixon."]]))
    assert main(["--name", "John Dean", str(pdf)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["document"]["format"] == "pdf"

    assert main(["--name", "John Dean", "--format", "epub", str(pdf)]) == 1
    assert "EPUB" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--name", "John Dean", "--save", str(pdf)])
    assert "--save needs --subject" in capsys.readouterr().err


def test_retrieved_at_carries_through():
    when = datetime(2024, 1, 2, tzinfo=UTC)
    doc = load_document(ZNC.encode(), url="https://logs.example/x", retrieved_at=when)
    assert doc.metadata()["retrieved_at"] == when.isoformat()
    assert doc.url == "https://logs.example/x"

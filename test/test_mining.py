"""Text mining (hominy.mining). The spaCy tests are skipped without the
``mining`` extra."""

from datetime import UTC, datetime

import pytest

from hominy.mining.document import Anchor, Document
from hominy.mining.findings import Finding, claims, combine, confidence, to_source
from hominy.mining.identifiers import find_identifiers
from hominy.mining.relations import load_rules, make_rule
from hominy.mining.subject import Subject

#
# Without spaCy
#


def test_document_locate():
    text = "Chapter one.\nJD spoke.\fPage two\nmore"
    doc = Document(text, anchors=[Anchor(13, chapter="1", speaker="JD")])
    assert doc.locate(0) == {"line": 1, "page": "1"}
    assert doc.locate(14) == {"line": 2, "page": "1", "chapter": "1", "speaker": "JD"}
    where = doc.locate(text.index("more"))
    assert where["line"] == 3 and where["page"] == "2" and where["speaker"] == "JD"
    assert doc.describe(text.index("more")) == "chapter 1, page 2, line 3, speaker JD"


def test_confidence_and_claims():
    assert confidence("regex-email") == 0.9
    assert confidence("dependency", 0.5) == 0.3
    assert combine([0.3, 0.3]) == 0.51
    assert combine([]) == 0

    def rel(kind, a, b, score):
        about = {
            "kind": kind,
            "undirected": kind == "married_to",
            "from": {"name": a},
            "to": {"name": b},
            "rule": "r",
            "date": None,
        }
        return Finding("relationship", "dependency", 0, 1, "x", score, about)

    found = [
        rel("married_to", "JD", "Mo", 0.6),
        rel("married_to", "Mo", "JD", 0.6),  # undirected: the same claim
        rel("works_for", "JD", "Nixon", 0.3),
    ]
    result = claims(found)
    assert [c["findings"] for c in result] == [[0, 1], [2]]
    assert result[0]["confidence"] == 0.84


def test_to_source():
    when = datetime(2024, 5, 1, tzinfo=UTC)
    doc = Document("a\nJD works for Acme.", url="https://x.org", retrieved_at=when)
    finding = Finding(
        "relationship",
        "dependency",
        2,
        19,
        "JD works for Acme",
        0.6,
        {"rule": "works_for:verb_prep:work"},
        snippet="JD works for Acme.",
    )
    source = to_source(finding, doc, confidence=0.75)
    assert source == {
        "url": "https://x.org",
        "retrieved_at": when,
        "confidence": 0.75,
        "datafile_uuid": None,
        "description": "line 2 (rule works_for:verb_prep:work)",
        "quote": "JD works for Acme.",
        "method": "mining:dependency",
    }


def test_find_identifiers():
    pytest.importorskip("phonenumbers")
    text = (
        "Mail JD@Example.com or @jdean (see https://en.wikipedia.org/wiki/"
        "John_Dean_(lawyer)). Call (202) 456-1414 or +44 20 7946 0958. "
        "Host 192.168.1.10 and 2001:db8::1, not 12:30:45 or 1.2.3.4.5."
    )
    found = [(m.kind, m.value) for m in find_identifiers(text)]
    assert found == [
        ("email", "jd@example.com"),
        ("username", "jdean"),
        ("url", "https://en.wikipedia.org/wiki/John_Dean_(lawyer)"),
        ("phone", "+12024561414"),
        ("phone", "+442079460958"),
        ("ip", "192.168.1.10"),
        ("ip", "2001:db8::1"),
    ]
    assert [m.kind for m in find_identifiers("(202) 456-1414", region=None)] == []


def test_rules():
    rules = load_rules()
    assert {"works_for", "married_to", "attended"} <= {r.kind for r in rules}
    with pytest.raises(ValueError, match="shape"):
        make_rule({"kind": "knows", "shape": "nope"}, "bad")
    with pytest.raises(ValueError, match="x and y"):
        make_rule({"kind": "knows", "dependency": [{"RIGHT_ID": "x"}]}, "bad")


def test_subject():
    subject = Subject(
        [" John Dean ", "John Dean", ""], identifiers=[("email", "JD@X.org ")]
    )
    assert subject.names == ["John Dean"]
    assert subject.identifiers == [("email", "jd@x.org")]
    with pytest.raises(ValueError):
        Subject([""])


#
# With spaCy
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


TEXT = (
    "John W. Dean worked for Richard Nixon at the White House. "
    "Dean married Maureen Kane in October 1972. Dean is the son of Sarah Dean.\n"
    "Nixon fired Dean on April 30, 1973. "
    "He testified before the Senate Watergate Committee in June 1973. "
    "Dean met Bob Woodward in Washington.\n"
    "Contact: jdean@example.com, @johnwdean."
)
DEAN = Subject(
    ["John Dean", "John Wesley Dean III"],
    uuid="dean",
    identifiers=[("email", "jdean@example.com")],
)


def _relationships(result) -> set[tuple]:
    return {
        (
            f["extractor"],
            f["about"]["kind"],
            f["about"]["from"]["name"],
            f["about"]["to"]["name"],
            f["about"]["date"],
        )
        for f in result["findings"]
        if f["type"] == "relationship"
    }


def test_mine(nlp):
    from hominy.mining.extract import mine

    result = mine(TEXT, DEAN, nlp=nlp)
    by_type = {}
    for f in result["findings"]:
        by_type.setdefault(f["type"], []).append(f)

    mentions = [(f["text"], f["extractor"]) for f in by_type["mention"]]
    assert mentions[0] == ("John W. Dean", "name-fuzzy")
    assert ("Dean", "name-partial") in mentions
    assert all(f["about"]["element_uuid"] == "dean" for f in by_type["mention"])

    identifiers = {
        (f["about"]["kind"], f["about"]["value"], f["about"]["subject"])
        for f in by_type["identifier"]
    }
    assert identifiers == {
        ("email", "jdean@example.com", True),
        ("username", "johnwdean", False),
    }
    # "@johnwdean" isn't also an organization.
    names = {f["about"]["name"] for f in by_type["entity"]}
    assert "Richard Nixon" in names and "@johnwdean" not in names

    dates = {f["about"]["value"] for f in by_type["date"]}
    assert {"1972-10", "1973-06", "1973-04-30"} <= dates

    rels = _relationships(result)
    assert ("dependency", "works_for", "John Dean", "Richard Nixon", None) in rels
    assert ("dependency", "works_for", "John Dean", "White House", None) in rels
    assert ("dependency", "married_to", "John Dean", "Maureen Kane", "1972-10") in rels
    assert ("dependency", "parent_of", "Sarah Dean", "John Dean", None) in rels
    # "He" is Dean, the last person named before it.
    assert (
        "dependency",
        "testified_to",
        "John Dean",
        "Senate Watergate Committee",
        "1973-06",
    ) in rels
    assert ("dependency", "fired", "Nixon", "John Dean", "1973-04-30") in rels
    assert ("dependency", "knows", "John Dean", "Bob Woodward", None) in rels
    # Named in the same sentence, without a pattern: a weak related_to.
    assert ("cooccurrence", "related_to", "John Dean", "Washington", None) in rels

    for f in result["findings"]:
        assert TEXT[f["start"] : f["end"]] == f["text"]
        assert f["text"] in f["snippet"] or f["type"] == "relationship"
        assert 0 < f["score"] <= 1 and f["location"]["line"] >= 1
    assert all(0 < c["confidence"] <= 1 for c in result["claims"])


def test_mine_kinds(nlp):
    from hominy.mining.extract import mine

    result = mine(TEXT, DEAN, kinds=["Married To"], nlp=nlp)
    assert result["kinds"] == ["married_to"]
    assert {r[1] for r in _relationships(result)} == {"married_to"}


def test_mine_kind_types(nlp):
    """A kind is only read where it can link the two ends: Akron is a
    place, so "attended" (a person attends an event) doesn't apply."""
    from hominy.mining.extract import mine

    text = "Jane Roe attended the Woodstock festival. Jane Roe attended Akron."
    rels = _relationships(mine(text, Subject(["Jane Roe"]), nlp=nlp))
    kinds = {(kind, to) for _, kind, _, to, _ in rels}
    assert ("attended", "Akron") not in kinds


def test_mine_custom_rule(nlp):
    from hominy.mining.extract import mine
    from hominy.relationship.kinds import KINDS, Kind

    rule = make_rule(
        {"kind": "mentored", "shape": "verb_object", "lemmas": ["mentor"]}, "x"
    )
    rules = {
        **KINDS,
        "mentored": Kind(
            "mentored", frozenset({"person"}), frozenset({"person"}), builtin=False
        ),
    }
    text = "Jane Roe was mentored by Ann Smith."
    result = mine(text, Subject(["Jane Roe"]), rules=[rule], kind_rules=rules, nlp=nlp)
    assert ("dependency", "mentored", "Ann Smith", "Jane Roe", None) in _relationships(
        result
    )


def test_mine_relative_dates(nlp):
    from hominy.mining.extract import mine

    text = "Jane Roe flew to Paris yesterday."
    plain = mine(text, Subject(["Jane Roe"]), nlp=nlp)
    assert not [f for f in plain["findings"] if f["type"] == "date"]
    doc = Document(text, retrieved_at=datetime(2024, 5, 2, 9, tzinfo=UTC))
    dated = mine(doc, Subject(["Jane Roe"]), nlp=nlp)
    assert [f["about"]["value"] for f in dated["findings"] if f["type"] == "date"] == [
        "2024-05-01"
    ]
    assert ("dependency", "visited", "Jane Roe", "Paris", "2024-05-01") in (
        _relationships(dated)
    )


def test_mine_api(nlp, client, session, project):
    from hominy.identifier.api import add_alias, create_identifier
    from hominy.person.api import create_person
    from hominy.relationship.api import create_relationship

    dean = create_person(
        session, project_uuids=[project], name="Dean", fullname="John Wesley Dean III"
    )
    add_alias(session, dean["uuid"], "Johnny Dean")
    email = create_identifier(
        session, project_uuids=[project], kind="email", value="jd@example.com"
    )
    create_relationship(
        session, from_uuid=dean["uuid"], kind="uses", to_uuid=email["uuid"]
    )

    text = "Johnny Dean (jd@example.com) worked for the Acme Corporation."
    r = client.post(
        f"/api/mine?subject={dean['uuid']}&kind=works_for"
        "&url=https://example.org/a&retrieved_at=2024-05-01T00:00:00Z",
        content=text.encode(),
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["subject"]["names"] == ["Dean", "John Wesley Dean III", "Johnny Dean"]
    assert body["subject"]["identifiers"] == [
        {"kind": "email", "value": "jd@example.com"}
    ]
    assert body["document"]["url"] == "https://example.org/a"
    found = {f["type"]: f for f in body["findings"]}
    assert found["mention"]["text"] == "Johnny Dean"
    assert found["identifier"]["about"]["subject"] is True
    assert found["relationship"]["about"]["kind"] == "works_for"
    assert found["relationship"]["about"]["to"]["name"] == "Acme Corporation"

    r = client.post(
        f"/api/mine?subject={dean['uuid']}&kind=nope",
        content=b"x",
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 422 and "nope" in r.text
    missing = "00000000-0000-0000-0000-000000000000"
    r = client.post(f"/api/mine?subject={missing}", content=b"x")
    assert r.status_code == 404


def test_cli(nlp, tmp_path, capsys):
    import json

    from hominy.mining.cli import main

    path = tmp_path / "a.txt"
    path.write_text("Jane Roe married John Smith. Mail jane@roe.org.")
    code = main(["--name", "Jane Roe", "--identifier", "email:jane@roe.org", str(path)])
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    kinds = {c["about"].get("kind") for c in result["claims"]}
    assert {"married_to", "email"} <= kinds

    assert main(["--name", "Jane Roe", "--identifier", "bad", str(path)]) == 1
    assert "KIND:VALUE" in capsys.readouterr().err

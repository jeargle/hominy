"""Graph update proposals (hominy.proposal) and merging elements. The mining
tests are skipped without the ``mining`` extra."""

import pytest

from hominy.identifier.api import add_alias, create_identifier, request_aliases
from hominy.main.api import (
    InvalidValueError,
    NotFoundError,
    create_note,
    create_source,
    request_element,
    request_notes,
    request_sources,
)
from hominy.main.merge import merge_elements
from hominy.organization.api import create_organization
from hominy.person.api import create_person, request_person
from hominy.proposal.api import (
    commit_proposal,
    create_proposal,
    propose_fusion,
    request_proposal,
    request_proposals,
    set_item_status,
)
from hominy.relationship.api import create_relationship, request_relationships

#
# Merging
#


def _rels(session, uuid):
    return sorted(
        (r["kind"], str(r["from_uuid"]), str(r["to_uuid"]))
        for r in request_relationships(session, element_uuid=uuid)
    )


def test_merge_elements(session, project):
    from hominy.project.api import create_project

    other = create_project(session, name="other")["uuid"]
    a = create_person(session, name="John Dean", project_uuids=[project])
    b = create_person(
        session,
        name="J. Dean",
        fullname="John Wesley Dean III",
        project_uuids=[project, other],
    )
    wh = create_organization(session, name="White House", project_uuids=[project])
    create_relationship(
        session, from_uuid=a["uuid"], to_uuid=wh["uuid"], kind="works_for"
    )
    dup = create_relationship(
        session, from_uuid=b["uuid"], to_uuid=wh["uuid"], kind="works_for"
    )
    create_source(session, dup["uuid"], quote="worked for", method="manual")
    create_relationship(session, from_uuid=a["uuid"], to_uuid=b["uuid"], kind="knows")
    create_note(session, b["uuid"], "from b")
    add_alias(session, a["uuid"], "Johnny")
    add_alias(session, b["uuid"], "Johnny")
    for person in (a, b):
        email = create_identifier(
            session, kind="email", value="jd@x.org", project_uuids=[project]
        )
        create_relationship(
            session, from_uuid=person["uuid"], to_uuid=email["uuid"], kind="uses"
        )

    merge_elements(session, a["uuid"], b["uuid"])
    with pytest.raises(NotFoundError):
        request_element(session, b["uuid"])
    kept = request_person(session, a["uuid"])
    assert kept["fullname"] == "John Wesley Dean III"  # filled from b
    assert set(kept["project_uuids"]) == {project, other}
    assert [n["text"] for n in request_notes(session, a["uuid"])] == ["from b"]
    aliases = sorted(x["value"] for x in request_aliases(session, a["uuid"]))
    assert aliases == ["J. Dean", "Johnny"]  # one Johnny, and b's name
    rels = request_relationships(session, element_uuid=a["uuid"])
    kinds = sorted(r["kind"] for r in rels)
    # The link between them is gone, the duplicate works_for folded (with
    # its source), and the two jd@x.org nodes are one.
    assert kinds == ["uses", "uses", "uses", "works_for"]
    works = next(r for r in rels if r["kind"] == "works_for")
    assert [s["quote"] for s in request_sources(session, works["uuid"])] == [
        "worked for"
    ]


def test_merge_errors(session, project, client):
    a = create_person(session, name="A", project_uuids=[project])
    o = create_organization(session, name="O", project_uuids=[project])
    with pytest.raises(InvalidValueError, match="same type"):
        merge_elements(session, a["uuid"], o["uuid"])
    with pytest.raises(InvalidValueError, match="itself"):
        merge_elements(session, a["uuid"], a["uuid"])
    b = create_person(session, name="B", project_uuids=[project])
    r = client.post(
        f"/api/elements/{a['uuid']}/merge", json={"drop_uuid": str(b["uuid"])}
    )
    assert r.status_code == 200 and r.json()["name"] == "A"
    r = client.post(
        f"/api/elements/{a['uuid']}/merge", json={"drop_uuid": str(o["uuid"])}
    )
    assert r.status_code == 422


#
# Proposals without mining
#


def _people(session, project):
    dean = create_person(session, name="John Dean", project_uuids=[project])
    nixon = create_person(session, name="Richard Nixon", project_uuids=[project])
    return dean, nixon


def test_commit_and_dependencies(session, project):
    dean, nixon = _people(session, project)
    ref = {"uuid": str(dean["uuid"]), "name": "John Dean", "type": "person"}
    findings = [
        {
            "type": "relationship",
            "extractor": "dependency",
            "start": 0,
            "end": 5,
            "text": "Dean married Mo",
            "score": 0.6,
            "about": {"kind": "married_to", "rule": "married_to:x"},
            "snippet": "Dean married Mo in 1972.",
            "location": {"line": 3},
            "document": 0,
        }
    ]
    proposal = create_proposal(
        session,
        project,
        "build-out",
        [
            {
                "operation": "add_element",
                "payload": {"type": "person", "values": {"name": "Mo"}},
            },
            {
                "operation": "add_relationship",
                "payload": {
                    "kind": "married_to",
                    "from": ref,
                    "to": {"item": 0, "name": "Mo", "type": "person"},
                    "start_date": "1972-10-01",
                },
                "confidence": 0.6,
                "finding_ids": [0],
            },
            {"operation": "add_source", "payload": {"target": ref}, "finding_ids": [0]},
        ],
        documents=[{"url": "https://x.org/a", "retrieved_at": None, "format": "text"}],
        findings=findings,
    )
    uuid = proposal["uuid"]
    # Accepting the relationship accepts the new person it needs...
    result = set_item_status(session, uuid, "accepted", positions=[1])
    assert [i["status"] for i in result["items"]] == ["accepted", "accepted", "pending"]
    # ...and rejecting the person rejects the relationship.
    result = set_item_status(session, uuid, "rejected", positions=[0])
    assert [i["status"] for i in result["items"]] == ["rejected", "rejected", "pending"]
    set_item_status(session, uuid, "accepted", min_confidence=0.5)
    result = set_item_status(session, uuid, "rejected", where_status="pending")
    assert [i["status"] for i in result["items"]] == [
        "accepted",
        "accepted",
        "rejected",
    ]

    result = commit_proposal(session, uuid)
    assert result["status"] == "closed"
    assert result["counts"]["applied"] == 2
    mo = result["items"][0]["result"]["uuid"]
    rel = request_relationships(session, element_uuid=mo)[0]
    assert rel["kind"] == "married_to" and str(rel["start_date"]) == "1972-10-01"
    [source] = request_sources(session, rel["uuid"])
    assert source["quote"] == "Dean married Mo in 1972."
    assert source["method"] == "mining:dependency"
    assert source["url"] == "https://x.org/a"
    assert source["description"] == "line 3 (rule married_to:x)"
    with pytest.raises(InvalidValueError, match="closed"):
        set_item_status(session, uuid, "pending")


def test_commit_is_all_or_nothing(session, project):
    dean, nixon = _people(session, project)
    a = {"uuid": str(dean["uuid"]), "name": "John Dean", "type": "person"}
    b = {"uuid": str(nixon["uuid"]), "name": "Richard Nixon", "type": "person"}
    proposal = create_proposal(
        session,
        project,
        "build-out",
        [
            {
                "operation": "add_relationship",
                "payload": {"kind": "works_for", "from": a, "to": b},
            },
            # A person can't be located_in a person: this one fails.
            {
                "operation": "add_relationship",
                "payload": {"kind": "located_in", "from": a, "to": b},
            },
        ],
    )
    set_item_status(session, proposal["uuid"], "accepted")
    with pytest.raises(InvalidValueError, match="nothing was committed"):
        commit_proposal(session, proposal["uuid"])
    assert request_relationships(session, element_uuid=dean["uuid"]) == []
    items = request_proposal(session, proposal["uuid"])["items"]
    assert [i["status"] for i in items] == ["accepted", "accepted"]
    assert items[0]["error"] is None and "located_in" in items[1]["error"]

    set_item_status(session, proposal["uuid"], "rejected", positions=[1])
    result = commit_proposal(session, proposal["uuid"])
    assert [i["status"] for i in result["items"]] == ["applied", "rejected"]
    assert _rels(session, dean["uuid"]) == [
        ("works_for", str(dean["uuid"]), str(nixon["uuid"]))
    ]


def test_fusion(session, project):
    dean = create_person(session, name="John Dean", project_uuids=[project])
    dean2 = create_person(session, name="John W. Dean", project_uuids=[project])
    jd = create_person(session, name="J. D.", project_uuids=[project])
    create_person(session, name="Maureen Dean", sex="f", project_uuids=[project])
    shared = create_identifier(
        session, kind="email", value="x@y.org", project_uuids=[project]
    )
    for person in (dean, jd):  # the same node: not evidence
        create_relationship(
            session, from_uuid=person["uuid"], to_uuid=shared["uuid"], kind="uses"
        )
    other = create_identifier(
        session, kind="phone", value="+1 555 0100", project_uuids=[project]
    )
    mine = create_identifier(
        session, kind="phone", value="+15550100", project_uuids=[project]
    )
    create_relationship(
        session, from_uuid=dean2["uuid"], to_uuid=other["uuid"], kind="uses"
    )
    create_relationship(
        session, from_uuid=jd["uuid"], to_uuid=mine["uuid"], kind="uses"
    )

    proposal = propose_fusion(session, project_uuid=project)
    pairs = {
        (i["payload"]["keep"]["name"], i["payload"]["drop"]["name"]): i
        for i in proposal["items"]
    }
    # The one with more links is kept.
    assert set(pairs) == {("John Dean", "John W. Dean"), ("J. D.", "John W. Dean")}
    reasons = pairs[("John Dean", "John W. Dean")]["payload"]["reasons"]
    assert "names alike" in reasons[0]
    assert pairs[("J. D.", "John W. Dean")]["confidence"] == 0.8  # phone

    # Only pairs with the subject.
    proposal = propose_fusion(session, [jd["uuid"]])
    assert [i["summary"] for i in proposal["items"]] == [
        "Merge John W. Dean into J. D."
    ]
    set_item_status(session, proposal["uuid"], "accepted")
    result = commit_proposal(session, proposal["uuid"])
    assert result["items"][0]["result"]["dropped"]["name"] == "John W. Dean"
    notes = request_notes(session, jd["uuid"])
    assert notes[0]["text"].startswith("Merged person 'John W. Dean'")
    # Its name is an alias now, and its phone number the same node.
    assert [a["value"] for a in request_aliases(session, jd["uuid"])] == [
        "John W. Dean"
    ]
    assert request_proposals(session, project_uuid=project, status="closed")


#
# Mining into proposals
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
    "Dean met Bob Woodward in Washington.\n"
    "Write to John Dean at jdean@example.com or dean@other.org."
)


def _graph(session, project):
    dean = create_person(
        session,
        name="John Dean",
        fullname="John Wesley Dean III",
        project_uuids=[project],
    )
    nixon = create_person(session, name="Richard Nixon", project_uuids=[project])
    wh = create_organization(session, name="White House", project_uuids=[project])
    email = create_identifier(
        session, kind="email", value="jdean@example.com", project_uuids=[project]
    )
    create_relationship(
        session, from_uuid=dean["uuid"], to_uuid=email["uuid"], kind="uses"
    )
    create_relationship(
        session, from_uuid=dean["uuid"], to_uuid=wh["uuid"], kind="works_for"
    )
    fired = create_relationship(
        session, from_uuid=nixon["uuid"], to_uuid=dean["uuid"], kind="fired"
    )
    return dean, nixon, wh, fired


def _summaries(proposal) -> set[str]:
    return {i["summary"] for i in proposal["items"]}


def test_propose_build_out(nlp, session, project):
    from hominy.mining.document import Document
    from hominy.proposal.api import propose_mining

    dean, nixon, wh, fired = _graph(session, project)
    document = Document(TEXT, url="https://example.org/dean")
    proposal = propose_mining(session, document, [dean["uuid"]], nlp=nlp)
    summaries = _summaries(proposal)
    assert {
        "Evidence for John Dean",
        "Evidence for John Dean uses jdean@example.com",
        "Evidence for John Dean works_for White House",
        "John Dean works_for Richard Nixon",  # matched to the existing person
        "Evidence for Richard Nixon fired John Dean",  # "Nixon": last name
        "Set start_date of Richard Nixon fired John Dean to 1973-04-30",
        "New person: Maureen Kane",
        "John Dean married_to Maureen Kane (new)",
        "Sarah Dean (new) parent_of John Dean",
        "New email identifier: dean@other.org",
        "John Dean uses dean@other.org (new)",
    } <= summaries
    # Co-occurrence alone proposes nothing new.
    assert not any("Washington" in s for s in summaries)
    assert proposal["title"] == "https://example.org/dean: John Dean"
    by_summary = {i["summary"]: i for i in proposal["items"]}
    uses = by_summary["John Dean uses dean@other.org (new)"]
    assert uses["confidence"] == round(0.9 * 0.6, 4)

    positions = [
        by_summary[s]["position"]
        for s in (
            "John Dean married_to Maureen Kane (new)",
            "Set start_date of Richard Nixon fired John Dean to 1973-04-30",
            "Evidence for John Dean works_for White House",
        )
    ]
    set_item_status(session, proposal["uuid"], "accepted", positions=positions)
    result = commit_proposal(session, proposal["uuid"])
    assert result["counts"]["applied"] == 4  # with the new Maureen Kane
    assert result["status"] == "open"
    rels = {
        r["kind"]: r for r in request_relationships(session, element_uuid=dean["uuid"])
    }
    assert set(rels) == {"uses", "works_for", "fired", "married_to"}
    assert str(rels["fired"]["start_date"]) == "1973-04-30"
    [source] = request_sources(session, rels["works_for"]["uuid"])
    assert source["url"] == "https://example.org/dean"
    assert source["quote"].startswith("John W. Dean worked for")


def test_propose_evidence_subgraph(nlp, session, project):
    from hominy.mining.document import Document
    from hominy.proposal.api import propose_mining

    dean, nixon, wh, fired = _graph(session, project)
    proposal = propose_mining(
        session, Document(TEXT), [dean["uuid"]], mode="evidence", depth=1, nlp=nlp
    )
    # Only evidence (and dates) for what's there, between these elements.
    assert {i["operation"] for i in proposal["items"]} <= {
        "add_source",
        "update_field",
    }
    assert "Evidence for Richard Nixon fired John Dean" in _summaries(proposal)
    assert len(proposal["input"]["mined"]) == 3  # Dean, Nixon, White House


def test_proposal_api_and_ui(nlp, client, session, project):
    dean, nixon, wh, fired = _graph(session, project)
    r = client.post(
        f"/api/proposals/mine?subject={dean['uuid']}&mode=evidence&depth=1",
        content=TEXT.encode(),
        headers={"Content-Type": "text/plain"},
    )
    assert r.status_code == 201, r.text
    uuid = r.json()["uuid"]
    r = client.post(f"/api/proposals/{uuid}/items", json={"status": "accepted"})
    assert r.json()["counts"]["accepted"] == len(r.json()["items"])
    assert len(r.json()["items"]) > 1
    r = client.patch(f"/api/proposals/{uuid}/items/0", json={"status": "rejected"})
    assert r.json()["items"][0]["status"] == "rejected"
    r = client.post(f"/api/proposals/{uuid}/commit")
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["applied"] > 0
    assert client.get(f"/api/proposals?project={project}").json()[0]["uuid"] == uuid

    # The web pages.
    page = f"/projects/{project}"
    r = client.get(f"{page}/proposals/new?subject={dean['uuid']}")
    assert r.status_code == 200 and "Mine a document" in r.text
    r = client.post(
        f"{page}/proposals/new",
        data={"subject": str(dean["uuid"]), "mode": "build-out", "depth": "0"},
        files={"file": ("dean.txt", TEXT.encode(), "text/plain")},
        follow_redirects=False,
    )
    assert r.status_code == 303
    review = r.headers["location"]
    assert review.startswith(f"{page}/proposals/")
    r = client.get(review)
    assert "Maureen Kane" in r.text and "<mark>" in r.text
    r = client.post(
        f"{review}/items",
        data={"status": "accepted", "min_confidence": "0.5", "where_status": "pending"},
        headers={"HX-Request": "true"},
    )
    assert r.status_code == 200 and 'id="review"' in r.text
    r = client.post(f"{review}/commit", headers={"HX-Request": "true"})
    assert "Committed" in r.text
    r = client.get(f"{page}/proposals")
    assert r.status_code == 200 and "dean.txt" in r.text
    # Nothing to mine from: an error in the form.
    r = client.post(
        f"{page}/proposals/new",
        data={"subject": str(dean["uuid"]), "mode": "build-out"},
    )
    assert r.status_code == 422 and "Choose a file" in r.text
    r = client.post(f"{page}/proposals/fusion", follow_redirects=False)
    assert r.status_code == 303
    r = client.post(f"{review}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert client.get(review).status_code == 404

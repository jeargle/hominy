"""Graph update proposals: making them, reviewing them, committing them.

    from hominy.proposal.api import (
        commit_proposal, propose_fusion, propose_mining, set_item_status,
    )

    proposal = propose_mining(session, document, [dean_uuid], mode="build-out")
    set_item_status(session, proposal["uuid"], "accepted", min_confidence=0.5)
    commit_proposal(session, proposal["uuid"])

``propose_mining`` mines a document for one or more elements (and, with
``depth``, the elements around them) and turns the findings into items
(see ``hominy.proposal.build``); ``propose_fusion`` proposes merging
elements that may be the same (see ``hominy.proposal.fusion``). Nothing
changes in the graph until ``commit_proposal`` applies the accepted items,
all in one transaction: if one fails, none is applied.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from hominy.main import api as base
from hominy.main.models import Element, Note, utcnow
from hominy.proposal.models import Proposal, ProposalItem

OPERATIONS = ("add_element", "add_relationship", "add_source", "update_field", "merge")
STATUSES = ("pending", "accepted", "rejected")
#: The order a commit applies items in: elements before what links them,
#: merges last, so the other items still find what they point to.
APPLY_ORDER = {op: i for i, op in enumerate(OPERATIONS[:4])} | {"merge": 9}
#: Most sources one item adds (its surest findings).
MAX_SOURCES = 5
#: Most elements one mining proposal mines for.
MAX_SUBJECTS = 25
#: Element types a subgraph is mined for.
MINED_TYPES = ("person", "organization", "place", "event")


def _resources() -> dict:
    from hominy.event.api import EVENT
    from hominy.identifier.api import IDENTIFIER
    from hominy.organization.api import ORGANIZATION
    from hominy.person.api import PERSON
    from hominy.place.api import PLACE
    from hominy.relationship.api import RELATIONSHIP
    from hominy.webpage.api import ACCOUNT

    return {
        "person": PERSON,
        "organization": ORGANIZATION,
        "place": PLACE,
        "event": EVENT,
        "identifier": IDENTIFIER,
        "account": ACCOUNT,
        "relationship": RELATIONSHIP,
    }


#
# Reading
#


def _get(session: Session, uuid: UUID | str) -> Proposal:
    proposal = session.scalar(select(Proposal).where(Proposal.uuid == UUID(str(uuid))))
    if proposal is None:
        raise base.NotFoundError(f"Proposal {uuid} not found")
    return proposal


def describe(item: ProposalItem | dict) -> str:
    """One line saying what an item does."""
    if isinstance(item, ProposalItem):
        op, p = item.operation, item.payload
    else:
        op, p = item["operation"], item["payload"]

    def name(end):
        return end["name"] + (" (new)" if "item" in end else "")

    if op == "add_element":
        if p["type"] == "identifier":
            v = p["values"]
            return f"New {v['kind']} identifier: {v['value']}"
        return f"New {p['type']}: {p['values'].get('name')}"
    if op == "add_relationship":
        return f"{name(p['from'])} {p['kind']} {name(p['to'])}"
    if op == "add_source":
        return f"Evidence for {name(p['target'])}"
    if op == "update_field":
        return f"Set {p['field']} of {name(p['target'])} to {p['value']}"
    if op == "merge":
        return f"Merge {name(p['drop'])} into {name(p['keep'])}"
    return op


def _item_dict(item: ProposalItem) -> dict:
    return {
        "position": item.position,
        "operation": item.operation,
        "summary": describe(item),
        "payload": item.payload,
        "confidence": item.confidence,
        "finding_ids": item.finding_ids,
        "status": item.status,
        "result": item.result,
        "error": item.error,
    }


def _counts(proposal: Proposal) -> dict[str, int]:
    counts = dict.fromkeys((*STATUSES, "applied"), 0)
    for item in proposal.items:
        counts[item.status] = counts.get(item.status, 0) + 1
    return counts


def _proposal_dict(proposal: Proposal, full: bool = True) -> dict:
    result = {
        "uuid": proposal.uuid,
        "project_uuid": proposal.project.uuid if proposal.project_id else None,
        "mode": proposal.mode,
        "title": proposal.title,
        "status": proposal.status,
        "input": proposal.input,
        "documents": proposal.documents,
        "created_by": proposal.created_by,
        "created_at": proposal.created_at,
        "committed_at": proposal.committed_at,
        "counts": _counts(proposal),
    }
    if full:
        result["items"] = [_item_dict(i) for i in proposal.items]
        result["findings"] = proposal.findings
    return result


def request_proposal(session: Session, uuid: UUID | str) -> dict:
    """A proposal with its ``items`` and ``findings``."""
    return _proposal_dict(_get(session, uuid))


def request_proposals(
    session: Session,
    project_uuid: UUID | str | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """Proposals, newest first, without their items: those of one project,
    or with one ``status`` (``open`` or ``closed``)."""
    from hominy.project.models import Project

    stmt = select(Proposal).order_by(Proposal.id.desc()).limit(limit).offset(offset)
    if project_uuid is not None:
        project = base.get_element(session, Project, project_uuid)
        stmt = stmt.where(Proposal.project_id == project.id)
    if status:
        stmt = stmt.where(Proposal.status == status)
    return [_proposal_dict(p, full=False) for p in session.scalars(stmt)]


def delete_proposal(session: Session, uuid: UUID | str) -> None:
    """Throw a proposal away (what it already applied stays)."""
    session.delete(_get(session, uuid))
    session.commit()


#
# Making proposals
#


def create_proposal(
    session: Session,
    project_uuid: UUID | str,
    mode: str,
    items: list[dict],
    *,
    title: str | None = None,
    input: dict | None = None,
    documents: list[dict] | None = None,
    findings: list[dict] | None = None,
    created_by: str | None = None,
) -> dict:
    """Store a proposal. ``items`` are dicts with ``operation``,
    ``payload``, and optionally ``confidence`` and ``finding_ids``; they
    are numbered in order from 0, the ``item`` an element ref names."""
    from hominy.project.models import Project

    project = base.get_element(session, Project, project_uuid)
    proposal = Proposal(
        project_id=project.id,
        mode=mode,
        title=title,
        input=_jsonable(input or {}),
        documents=_jsonable(documents or []),
        findings=_jsonable(findings or []),
        created_by=created_by,
    )
    for position, item in enumerate(items):
        if item["operation"] not in OPERATIONS:
            raise base.InvalidValueError(f"unknown operation {item['operation']!r}")
        proposal.items.append(
            ProposalItem(
                position=position,
                operation=item["operation"],
                payload=_jsonable(item["payload"]),
                confidence=item.get("confidence"),
                finding_ids=list(item.get("finding_ids", [])),
            )
        )
    session.add(proposal)
    base.commit(session)
    return _proposal_dict(proposal)


def _jsonable(value):
    """UUIDs and datetimes as strings, so they can go in a JSON column."""
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _scope(session: Session, subject_uuids, project_uuid):
    """The ORM project and subject elements of a proposal: the project
    given, or else the first subject's first one (a project given as a
    subject stands for all its members)."""
    from hominy.project.models import Project

    subjects = [base.get_element(session, Element, u) for u in subject_uuids]
    if project_uuid is not None:
        project = base.get_element(session, Project, project_uuid)
    else:
        first = next((s for s in subjects), None)
        if first is None:
            raise base.MissingFieldError("give a subject or a project")
        project = first if isinstance(first, Project) else None
        if project is None:
            if not first.projects:
                raise base.InvalidValueError(f"{first.type} isn't in a project")
            project = first.projects[0]
    for subject in subjects:
        if subject is not project and project not in subject.projects:
            raise base.InvalidValueError(
                f"{subject.type} {subject.name!r} isn't in project {project.name!r}"
            )
    return project, subjects


def subgraph(
    session: Session, project, subjects: list[Element], depth: int, types=MINED_TYPES
) -> list[Element]:
    """The subjects (of ``types``), and with ``depth`` the elements that
    many links away from them inside ``project``. A project subject stands
    for all its members."""
    from hominy.project.models import Project

    found: dict[int, Element] = {}
    for subject in subjects:
        if isinstance(subject, Project):
            for member in subject.elements:
                found.setdefault(member.id, member)
            continue
        found.setdefault(subject.id, subject)
        if depth > 0:
            graph = base.request_graph(
                session, subject.uuid, depth=depth, project_uuid=project.uuid, raw=True
            )
            for node in graph["nodes"]:
                element = base.get_element(session, Element, node["uuid"])
                found.setdefault(element.id, element)
    return [e for e in found.values() if e.type in types]


def propose_mining(
    session: Session,
    document,
    subject_uuids: list[UUID | str],
    *,
    mode: str = "build-out",
    depth: int = 0,
    kinds: list[str] | None = None,
    project_uuid: UUID | str | None = None,
    nicks=(),
    region: str | None = "US",
    title: str | None = None,
    created_by: str | None = None,
    nlp=None,
) -> dict:
    """Mine ``document`` (a ``hominy.mining.document.Document``) for the
    subjects, and with ``depth`` the people, organizations, places and events
    that many links from them (at most ``MAX_SUBJECTS``), and store what it
    finds as a proposal.

    ``mode`` is ``build-out`` (new elements and relationships around them,
    and evidence for those already there) or ``evidence`` (only evidence for
    relationships between them). ``nicks`` are chat nicks of the first
    subject. Raises ``MiningUnavailable`` without spaCy."""
    from hominy.mining.extract import mine_element, parse
    from hominy.mining.nlp import load_nlp
    from hominy.proposal.build import MODES, ProposalBuilder

    if mode not in MODES:
        raise base.InvalidValueError(f"mode must be one of {', '.join(MODES)}")
    project, subjects = _scope(session, subject_uuids, project_uuid)
    nodes = subgraph(session, project, subjects, depth)
    if not nodes:
        raise base.InvalidValueError(
            "nothing to mine for: give a person, organization, place or event"
        )
    if len(nodes) > MAX_SUBJECTS:
        raise base.InvalidValueError(
            f"that's {len(nodes)} elements to mine for; at most {MAX_SUBJECTS}: "
            "give fewer subjects or a smaller depth"
        )
    nlp = nlp or load_nlp()
    parsed = parse(document, nlp)
    builder = ProposalBuilder(session, project, mode, [n.uuid for n in nodes])
    for i, node in enumerate(nodes):
        result = mine_element(
            session,
            node.uuid,
            document,
            kinds,
            nicks=nicks if i == 0 else (),
            region=region,
            nlp=nlp,
            parsed=parsed,
        )
        builder.add_result(result)
    items, findings, _documents = builder.finish()
    if title is None:
        names = ", ".join(s.name or s.type for s in subjects[:3])
        more = f" and {len(subjects) - 3} more" if len(subjects) > 3 else ""
        what = document.title or document.url or "a document"
        title = f"{what}: {names}{more}"
    return create_proposal(
        session,
        project.uuid,
        mode,
        items,
        title=title[:200],
        input={
            "subjects": [str(s.uuid) for s in subjects],
            "mined": [str(n.uuid) for n in nodes],
            "depth": depth,
            "kinds": kinds,
        },
        documents=[document.metadata()],
        findings=[f | {"document": 0} for f in findings],
        created_by=created_by,
    )


def _crawl_nodes(session: Session, project, subjects, depth: int) -> list[Element]:
    """What a crawl mines for: the subgraph, and for a webpage or account
    subject the people and organizations it belongs to."""
    nodes = {n.id: n for n in subgraph(session, project, subjects, depth)}
    for subject in subjects:
        if subject.type in ("webpage", "account"):
            for node in subgraph(session, project, [subject], max(depth, 1)):
                nodes.setdefault(node.id, node)
    return list(nodes.values())


def propose_crawl(
    session: Session,
    subject_uuids: list[UUID | str],
    *,
    seeds: list[str] = (),
    sites: list[str] = (),
    from_graph: bool = True,
    link_depth: int | None = None,
    max_pages: int | None = None,
    domains: list[str] | None = None,
    delay: float | None = None,
    cache=None,
    client=None,
    save: bool = False,
    mode: str = "build-out",
    depth: int = 0,
    kinds: list[str] | None = None,
    project_uuid: UUID | str | None = None,
    region: str | None = "US",
    title: str | None = None,
    created_by: str | None = None,
    nlp=None,
    crawler=None,
) -> dict:
    """Crawl the web from ``seeds`` (URLs), the ``sites`` of a site list
    (``{}`` stands for each username of the subjects) and, with
    ``from_graph``, the URLs of the subjects' webpages and accounts; mine
    each page fetched for the subjects (as ``propose_mining`` does, with
    ``mode``, ``depth`` and ``kinds``), and store what all the pages say as
    one proposal.

    The crawl (see ``hominy.mining.crawl.Crawler``) follows links
    ``link_depth`` deep, inside the seeds' hosts (or ``domains``), for at
    most ``max_pages`` pages, a request per host every ``delay`` seconds,
    obeying robots.txt. ``cache`` is a ``crawl.Cache`` (default: the one in
    ``HOMINY_CRAWL_CACHE``). With ``save``, each page that an item cites
    is kept as a DataFile in the project, linked to the
    subjects. The proposal's ``input`` records every page crawled and every
    URL skipped, and why. Raises ``MiningUnavailable`` without spaCy."""
    from hominy.mining import crawl
    from hominy.mining.adapters import load_document
    from hominy.mining.extract import mine_element, parse
    from hominy.mining.nlp import load_nlp
    from hominy.mining.store import save_datafile
    from hominy.mining.subject import load_subject
    from hominy.proposal.build import MODES, ProposalBuilder

    if mode not in MODES:
        raise base.InvalidValueError(f"mode must be one of {', '.join(MODES)}")
    project, subjects = _scope(session, subject_uuids, project_uuid)
    nodes = _crawl_nodes(session, project, subjects, depth)
    if not nodes:
        raise base.InvalidValueError(
            "nothing to mine for: give a person, organization, place or event "
            "(or a webpage or account that belongs to one)"
        )
    if len(nodes) > MAX_SUBJECTS:
        raise base.InvalidValueError(
            f"that's {len(nodes)} elements to mine for; at most {MAX_SUBJECTS}: "
            "give fewer subjects or a smaller depth"
        )
    urls = list(seeds)
    if from_graph:
        urls += crawl.seed_urls(session, subjects, project)
    if sites:
        usernames = [
            value
            for node in subjects
            if node.type != "project"
            for kind, value in load_subject(session, node.uuid).identifiers
            if kind == "username"
        ]
        if any("{}" in site for site in sites) and not usernames:
            raise base.InvalidValueError(
                "the site list has {} for usernames, but the subjects have none"
            )
        urls += crawl.site_urls(sites, usernames)
    urls = list(dict.fromkeys(u.strip() for u in urls if u.strip()))
    if not urls:
        raise base.InvalidValueError(
            "nowhere to start: give URLs or a site list, or add webpages, "
            "accounts or URL identifiers to the subjects"
        )
    if crawler is None:
        try:
            crawler = crawl.Crawler(
                max_depth=crawl.MAX_DEPTH if link_depth is None else link_depth,
                max_pages=max_pages or crawl.MAX_PAGES,
                domains=domains,
                delay=crawl.DELAY if delay is None else delay,
                cache=cache if cache is not None else crawl.Cache(),
                client=client,
            )
        except ValueError as e:
            raise base.InvalidValueError(str(e)) from None

    nlp = nlp or load_nlp()
    builder = ProposalBuilder(session, project, mode, [n.uuid for n in nodes])
    pages, skipped, saved = [], [], 0
    page_of: dict[int, tuple] = {}  # the builder's documents: their pages
    for got in crawler.crawl(urls):
        if isinstance(got, crawl.Skipped):
            skipped.append(got.to_dict())
            continue
        fetched = got.fetched
        try:
            document = load_document(
                fetched.content,
                filename=fetched.filename,
                content_type=fetched.content_type,
                url=fetched.url,
                retrieved_at=fetched.retrieved_at,
            )
        except (ValueError, ImportError) as e:
            skipped.append(got.to_dict() | {"reason": f"can't be read: {e}"})
            continue
        page = got.to_dict() | {"title": document.title, "claims": 0}
        pages.append(page)
        if not document.text.strip():
            continue
        parsed = parse(document, nlp)
        results = [
            mine_element(
                session,
                node.uuid,
                document,
                kinds,
                region=region,
                nlp=nlp,
                parsed=parsed,
            )
            for node in nodes
        ]
        page["claims"] = sum(len(r["claims"]) for r in results)
        known = len(builder.documents)
        for result in results:
            builder.add_result(result)
        for doc in builder.documents[known:]:
            page_of[id(doc)] = (fetched, document, page)  # the builder keeps doc
    if not pages:
        reasons = "; ".join(f"{s['url']}: {s['reason']}" for s in skipped[:5])
        raise base.InvalidValueError(f"no page could be crawled ({reasons})")
    items, findings, documents = builder.finish()
    for doc in documents if save else ():
        # Only the pages that items cite are kept.
        fetched, document, page = page_of[id(doc)]
        datafile = save_datafile(
            session,
            fetched.content,
            fetched.filename,
            project_uuids=[project.uuid],
            element_uuids=[s.uuid for s in subjects if s is not project],
            url=fetched.url,
            description=document.title,
        )
        doc["datafile_uuid"] = page["datafile_uuid"] = str(datafile["uuid"])
        saved += 1
    if title is None:
        names = ", ".join(s.name or s.type for s in subjects[:3])
        more = f" and {len(subjects) - 3} more" if len(subjects) > 3 else ""
        title = f"Crawl of {crawl.host_of(pages[0]['url'])}: {names}{more}"
    return create_proposal(
        session,
        project.uuid,
        mode,
        items,
        title=title[:200],
        input={
            "subjects": [str(s.uuid) for s in subjects],
            "mined": [str(n.uuid) for n in nodes],
            "depth": depth,
            "kinds": kinds,
            "crawl": {
                "seeds": urls,
                "link_depth": crawler.max_depth,
                "max_pages": crawler.max_pages,
                "domains": sorted(crawler.domains),
                "requests": crawler.requests,
                "pages": pages,
                "skipped": skipped,
                "saved": saved,
            },
        },
        documents=documents,
        findings=findings,
        created_by=created_by,
    )


def propose_fusion(
    session: Session,
    subject_uuids: list[UUID | str] = (),
    *,
    depth: int = 0,
    project_uuid: UUID | str | None = None,
    threshold: float | None = None,
    title: str | None = None,
    created_by: str | None = None,
) -> dict:
    """Propose merging elements of a project that may be the same (see
    ``hominy.proposal.fusion``): any pair in the project, or with subjects,
    pairs with one of them (or of the elements ``depth`` links away)."""
    from hominy.project.models import Project
    from hominy.proposal.build import ref
    from hominy.proposal.fusion import FUSION_TYPES, THRESHOLD, fusion_candidates

    project, subjects = _scope(session, subject_uuids, project_uuid)
    whole = not subjects or any(isinstance(s, Project) for s in subjects)
    ids = None
    if not whole:
        ids = [e.id for e in subgraph(session, project, subjects, depth, FUSION_TYPES)]
    candidates = fusion_candidates(
        session, project, ids, THRESHOLD if threshold is None else threshold
    )
    items = [
        {
            "operation": "merge",
            "payload": {
                "keep": ref(c["keep"]),
                "drop": ref(c["drop"]),
                "reasons": c["reasons"],
                "group": ref(c["keep"]),
            },
            "confidence": c["confidence"],
        }
        for c in candidates
    ]
    if title is None:
        title = "Duplicates in " + (
            project.name if whole else ", ".join(s.name or s.type for s in subjects)
        )
    return create_proposal(
        session,
        project.uuid,
        "fusion",
        items,
        title=title[:200],
        input={"subjects": [str(s.uuid) for s in subjects], "depth": depth},
        created_by=created_by,
    )


#
# Reviewing
#


def _dependencies(item: ProposalItem) -> list[int]:
    """Positions of the ``add_element`` items this item needs."""
    p = item.payload
    ends = [p.get(k) for k in ("from", "to", "target", "keep", "drop")]
    return [e["item"] for e in ends if isinstance(e, dict) and "item" in e]


def set_item_status(
    session: Session,
    uuid: UUID | str,
    status: str,
    positions: list[int] | None = None,
    min_confidence: float | None = None,
    max_confidence: float | None = None,
    where_status: str | None = None,
) -> dict:
    """Accept, reject or reset (``pending``) items of an open proposal: those
    at ``positions``, or all that aren't applied, with a confidence of at
    least ``min_confidence`` and below ``max_confidence``, and now in status
    ``where_status``, when given.

    Accepting an item accepts the new elements it needs; rejecting a new
    element rejects the items that need it. Returns the proposal."""
    if status not in STATUSES:
        raise base.InvalidValueError(f"status must be one of {', '.join(STATUSES)}")
    proposal = _get(session, uuid)
    if proposal.status != "open":
        raise base.InvalidValueError("this proposal is closed")
    by_position = {i.position: i for i in proposal.items}
    if positions is None:
        chosen = list(proposal.items)
    else:
        missing = [p for p in positions if p not in by_position]
        if missing:
            raise base.NotFoundError(f"no item {missing[0]} in this proposal")
        chosen = [by_position[p] for p in positions]
    chosen = [
        i
        for i in chosen
        if i.status != "applied"
        and (min_confidence is None or (i.confidence or 0) >= min_confidence)
        and (max_confidence is None or (i.confidence or 0) < max_confidence)
        and (where_status is None or i.status == where_status)
    ]
    todo = list(chosen)
    seen = set()
    while todo:
        item = todo.pop()
        if item.position in seen or item.status == "applied":
            continue
        seen.add(item.position)
        item.status = status
        item.error = None
        if status == "accepted":
            todo += [by_position[p] for p in _dependencies(item)]
        elif item.operation == "add_element":
            todo += [i for i in proposal.items if item.position in _dependencies(i)]
    session.commit()
    return _proposal_dict(proposal)


#
# Committing
#


class _Commit:
    """Applies accepted items, remembering what it made and merged."""

    def __init__(self, session: Session, proposal: Proposal):
        self.session = session
        self.proposal = proposal
        self.resources = _resources()
        self.items = {i.position: i for i in proposal.items}
        self.merged: dict[str, str] = {}

    def element(self, end: dict) -> Element:
        if "item" in end:
            made = self.items[end["item"]]
            if made.status != "applied" and not made.result:
                raise base.InvalidValueError(f"it needs item {end['item']} accepted")
            uuid = made.result["uuid"]
        else:
            uuid = end["uuid"]
        while uuid in self.merged:
            uuid = self.merged[uuid]
        return base.get_element(self.session, Element, uuid)

    def sources(self, element: Element, item: ProposalItem) -> None:
        from hominy.mining.findings import source_fields

        docs = self.proposal.documents
        for i in item.finding_ids[:MAX_SOURCES]:
            finding = self.proposal.findings[i]
            fields = source_fields(finding, docs[finding.get("document", 0)])
            if fields["datafile_uuid"] and not self._exists(fields["datafile_uuid"]):
                fields["datafile_uuid"] = None  # deleted since
            base.stage_source(self.session, element, fields)

    def _exists(self, uuid) -> bool:
        return (
            self.session.scalar(select(Element.id).where(Element.uuid == UUID(uuid)))
            is not None
        )

    def apply(self, item: ProposalItem) -> dict:
        p = item.payload
        op = item.operation
        project = [self.proposal.project.uuid]
        if op == "add_element":
            resource = self.resources[p["type"]]
            obj = base.stage(
                self.session, resource, p["values"] | {"project_uuids": project}
            )
            self.sources(obj, item)
            return {"uuid": str(obj.uuid)}
        if op == "add_relationship":
            a, b = self.element(p["from"]), self.element(p["to"])
            values = {"from_uuid": a.uuid, "to_uuid": b.uuid, "kind": p["kind"]}
            if p.get("start_date"):
                values["start_date"] = date.fromisoformat(p["start_date"])
            obj = base.stage(self.session, self.resources["relationship"], values)
            self.sources(obj, item)
            return {"uuid": str(obj.uuid)}
        if op == "add_source":
            target = self.element(p["target"])
            self.sources(target, item)
            return {"uuid": str(target.uuid)}
        if op == "update_field":
            target = self.element(p["target"])
            current = getattr(target, p["field"])
            if (None if current is None else str(current)) != p.get("old"):
                raise base.InvalidValueError(f"{p['field']} has changed since")
            value = p["value"]
            if p["field"] in ("start_date", "end_date"):
                value = date.fromisoformat(value)
            resource = self.resources[target.type]
            base.stage_update(self.session, resource, target, {p["field"]: value})
            self.sources(target, item)
            return {"uuid": str(target.uuid)}
        if op == "merge":
            from hominy.main.merge import stage_merge

            keep, drop = self.element(p["keep"]), self.element(p["drop"])
            if keep.id == drop.id:
                return {"uuid": str(keep.uuid)}
            dropped = {"uuid": str(drop.uuid), "name": drop.name}
            note = f"Merged {drop.type} {drop.name!r} ({drop.uuid}) into this"
            if p.get("reasons"):
                note += ": " + "; ".join(p["reasons"])
            stage_merge(self.session, keep, drop)
            self.merged[dropped["uuid"]] = str(keep.uuid)
            keep = self.element({"uuid": str(keep.uuid)})
            self.session.add(Note(element_id=keep.id, text=note))
            self.session.flush()
            return {"uuid": str(keep.uuid), "dropped": dropped}
        raise base.InvalidValueError(f"unknown operation {op!r}")


def commit_proposal(session: Session, uuid: UUID | str) -> dict:
    """Apply every accepted item of a proposal, in one transaction: new
    elements (in the proposal's project), relationships, sources (one per
    finding, its surest ``MAX_SOURCES``), field updates, then merges.
    Applied items say what they made in ``result``.

    If an item can't be applied, nothing is: the item gets an ``error`` and
    InvalidValueError says which. The proposal closes once no item is left
    pending or accepted. Returns the proposal."""
    proposal = _get(session, uuid)
    if proposal.status != "open":
        raise base.InvalidValueError("this proposal is closed")
    accepted = [i for i in proposal.items if i.status == "accepted"]
    if not accepted:
        raise base.InvalidValueError("no accepted items to commit")
    by_position = {i.position: i for i in proposal.items}
    for item in accepted:
        for needed in _dependencies(item):
            if by_position[needed].status not in ("accepted", "applied"):
                raise base.InvalidValueError(
                    f"item {item.position} ({describe(item)}) needs item "
                    f"{needed} ({describe(by_position[needed])}) accepted"
                )

    proposal_id = proposal.id
    commit = _Commit(session, proposal)
    results = {}
    failed = None
    try:
        for item in sorted(
            accepted, key=lambda i: (APPLY_ORDER[i.operation], i.position)
        ):
            failed = item.position
            results[item.position] = commit.apply(item)
            item.result = results[item.position]
            item.status = "applied"
    except Exception as e:
        session.rollback()
        message = str(e) or type(e).__name__
        proposal = session.get(Proposal, proposal_id)
        for item in proposal.items:
            if item.position == failed:
                item.error = message
        session.commit()
        raise base.InvalidValueError(
            f"item {failed} ({describe(by_position[failed])}): {message}; "
            "nothing was committed"
        ) from None
    for item in proposal.items:
        item.error = None
    proposal.committed_at = utcnow()
    if not any(i.status in ("pending", "accepted") for i in proposal.items):
        proposal.status = "closed"
    base.commit(session)
    session.expire_all()
    return request_proposal(session, proposal.uuid)

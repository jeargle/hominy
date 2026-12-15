"""Turning mining results into proposal items.

``ProposalBuilder.add_result`` reads what ``mine_element`` found about one
subject and proposes:

- ``add_source`` on the subject for the document's mentions of it
  (build-out only);
- ``add_source`` on the subject's identifiers the document names (on the
  relationship to the identifier, such as ``uses``, when there is one);
- for an email, phone number or handle the subject doesn't have yet, in a
  sentence that names the subject (or that the subject says, in a chat
  log): a new identifier and a ``uses`` relationship to it, at 60% of the
  finding's confidence, since the sentence may be about someone else's
  (build-out only);
- for each relationship found: ``add_source`` on the relationship if the
  graph already has it (and ``update_field`` to fill its start date from a
  full date in the sentence), or else ``add_relationship``, to an element
  already in the project when the other end's name matches one (its name,
  full name or aliases; exactly, nearly, or by last name), or to a new
  element (``add_element``) when it doesn't (build-out only). A new
  element's type comes from the entity label and what the kind allows; a
  name spaCy didn't label is only proposed when it's capitalized and the
  kind allows one type. Co-occurrence alone never proposes a new element:
  it is evidence for any relationship between the two, or else a weak
  ``related_to`` between two elements already in the project.

In ``evidence`` mode only the relationships between the given elements
(the subgraph) count, and only as evidence for relationships the graph
already has.
"""

import re
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hominy.main.models import Element
from hominy.mining.findings import combine
from hominy.relationship.kinds import ANY

#: Element types mining looks for and proposes.
NODE_TYPES = ("person", "organization", "place", "event")
#: How sure an identifier found near the subject is the subject's.
ATTRIBUTION = 0.6
#: Identifier kinds proposed as the subject's (not URLs or IP addresses,
#: which a sentence about someone usually names for other reasons).
OWN_IDENTIFIERS = ("email", "phone", "username")
#: Lowest fuzzy score (0-100) for a name to match an element.
MATCH_THRESHOLD = 90
FULL_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MODES = ("build-out", "evidence")


def ref(element: Element) -> dict:
    """How a payload names an element already in the database."""
    name = element.name or getattr(element, "value", None) or element.type
    return {"uuid": str(element.uuid), "name": name, "type": element.type}


def ref_key(end: dict) -> str:
    return end["uuid"] if "uuid" in end else f"item:{end['item']}"


class Resolver:
    """Finds the element of a project a name stands for, among its people,
    organizations, places and events (by name, full name and aliases)."""

    def __init__(self, session: Session, project_id: int):
        from hominy.identifier.api import request_name_list
        from hominy.project.models import project_element as pe

        members = select(pe.c.element_id).where(pe.c.project_id == project_id)
        elements = session.scalars(
            select(Element)
            .where(Element.id.in_(members), Element.type.in_(NODE_TYPES))
            .order_by(Element.id)
        ).all()
        self.candidates = []
        for element in elements:
            if element.type in ("person", "organization"):
                names = request_name_list(session, element.uuid)
            else:
                names = [element.name] if element.name else []
            if names:
                self.candidates.append((ref(element), names))

    def find(self, name: str, types) -> dict | None:
        return match_name(name, types, self.candidates)


def match_name(name: str, types, candidates: list[tuple[dict, list[str]]]):
    """The candidate (``(ref, names)`` pairs) of one of ``types`` that
    ``name`` names: exactly (ignoring case and titles), nearly (a fuzzy
    score of ``MATCH_THRESHOLD``), or for people by last name alone. None if
    nothing matches or two candidates match equally well."""
    from hominy.mining.extract import _best_fuzzy, _strip_titles

    key = _strip_titles(name)
    if not key:
        return None
    pool = [(r, names) for r, names in candidates if r["type"] in types]
    exact = [r for r, names in pool if key in {_strip_titles(n) for n in names}]
    if exact:
        return _unique(exact)
    scored = []
    for r, names in pool:
        score = _best_fuzzy(name, names)[1]
        if score >= MATCH_THRESHOLD:
            scored.append((score, r))
        elif r["type"] == "person" and len(key.split()) == 1:
            last = {_strip_titles(n).split()[-1] for n in names if " " in n.strip()}
            if key in last:
                scored.append((MATCH_THRESHOLD - 1, r))
    if not scored:
        return None
    best = max(s for s, _ in scored)
    return _unique([r for s, r in scored if s == best])


def _unique(refs: list[dict]) -> dict | None:
    uuids = {ref_key(r) for r in refs}
    return refs[0] if len(uuids) == 1 else None


class ProposalBuilder:
    """Collects proposal items, merging those that propose the same thing.

    ``items`` are dicts (``operation``, ``payload``, ``finding_ids``), with
    their scores kept until ``finish`` gives each its confidence.
    ``findings`` and ``documents`` are what the items' ``finding_ids``
    point to."""

    def __init__(self, session: Session, project, mode: str, subjects=()):
        from hominy.relationship.api import kind_rules

        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        self.session = session
        self.project = project
        self.mode = mode
        #: The elements mined for: in evidence mode, both ends must be one.
        self.subjects = {str(u) for u in subjects}
        self.rules = kind_rules(session)
        self.resolver = Resolver(session, project.id)
        self.items: list[dict] = []
        self.keys: dict[tuple, int] = {}
        self.findings: list[dict] = []
        self.documents: list[dict] = []
        self.new_elements: list[tuple[dict, list[str]]] = []

    # Items

    def add(self, key, operation, payload, finding_ids, scores, group=None) -> int:
        """The position of the item for ``key``, made if it's new; its
        findings and scores are added to."""
        if key in self.keys:
            item = self.items[self.keys[key]]
            item["finding_ids"] += [i for i in finding_ids if i not in item["fids"]]
            item["fids"].update(finding_ids)
            item["scores"] += scores
            return self.keys[key]
        position = len(self.items)
        self.items.append(
            {
                "operation": operation,
                "payload": payload | ({"group": group} if group else {}),
                "finding_ids": list(finding_ids),
                "fids": set(finding_ids),
                "scores": list(scores),
            }
        )
        self.keys[key] = position
        return position

    def new_element(self, type_: str, name: str, group: dict) -> dict:
        """The ``{"item", "name", "type"}`` of a proposed new element, reusing
        one already proposed under a matching name."""
        found = match_name(name, [type_], self.new_elements)
        if found is not None:
            return found
        position = self.add(
            ("element", type_, name.casefold()),
            "add_element",
            {"type": type_, "values": {"name": name}},
            [],
            [],
            group,
        )
        end = {"item": position, "name": name, "type": type_}
        self.new_elements.append((end, [name]))
        return end

    # Mining results

    def add_result(self, result: dict) -> None:
        """Propose what one ``mine_element`` result says about its subject."""
        from hominy.main.api import get_element

        if result["document"] in self.documents:  # mined for another subject
            document = self.documents.index(result["document"])
        else:
            document = len(self.documents)
            self.documents.append(result["document"])
        offset = len(self.findings)
        findings = result["findings"]
        self.findings += [f | {"document": document} for f in findings]
        subject = get_element(self.session, Element, result["subject"]["uuid"])
        mentioned = {f["snippet"] for f in findings if f["type"] == "mention"}

        claims = result["claims"]
        for claim in claims:
            claim["ids"] = [offset + i for i in claim["findings"]]
            claim["scores"] = [findings[i]["score"] for i in claim["findings"]]
        self._new_ends(subject, [c for c in claims if c["type"] == "relationship"])
        for claim in claims:
            if claim["type"] == "mention" and self.mode == "build-out":
                self.add(
                    ("source", str(subject.uuid)),
                    "add_source",
                    {"target": ref(subject)},
                    claim["ids"],
                    claim["scores"],
                    ref(subject),
                )
            elif claim["type"] == "identifier":
                snippets = {findings[i]["snippet"] for i in claim["findings"]}
                self._identifier(subject, claim, bool(snippets & mentioned))
            elif claim["type"] == "relationship":
                self._relationship(subject, claim)

    def _identifier(self, subject, claim, near_subject: bool) -> None:
        from hominy.identifier.api import _held_by
        from hominy.identifier.models import Identifier
        from hominy.project.models import project_element as pe

        about = claim["about"]
        group = ref(subject)
        if about["subject"]:
            members = select(pe.c.element_id).where(pe.c.project_id == self.project.id)
            nodes = self.session.scalars(
                select(Identifier).where(
                    Identifier.kind == about["kind"],
                    Identifier.value == about["value"],
                    Identifier.id.in_(members),
                )
            ).all()
            for node in nodes:
                if node is not subject and not _held_by(self.session, node, subject):
                    continue
                # Evidence for the link ("uses"), or else the identifier.
                links = self._existing((ref(subject), ref(node)), None)
                targets = [_rel_ref(r) for r in links] or [ref(node)]
                for target in targets:
                    self.add(
                        ("source", target["uuid"]),
                        "add_source",
                        {"target": target},
                        claim["ids"],
                        claim["scores"],
                        group,
                    )
            return
        if (
            self.mode != "build-out"
            or not near_subject
            or about["kind"] not in OWN_IDENTIFIERS
            or not self.rules["uses"].allows(subject.type, "identifier")
        ):
            return
        position = self.add(
            ("identifier", about["kind"], about["value"]),
            "add_element",
            {
                "type": "identifier",
                "values": {"kind": about["kind"], "value": about["value"]},
            },
            [],
            [],
            group,
        )
        new = {"item": position, "name": about["value"], "type": "identifier"}
        scores = [s * ATTRIBUTION for s in claim["scores"]]
        self.add(
            ("relationship", "uses", str(subject.uuid), ref_key(new)),
            "add_relationship",
            {"kind": "uses", "from": ref(subject), "to": new},
            claim["ids"],
            scores,
            group,
        )

    def _other_end(self, subject, claim):
        """``(side, other end, types it may be)`` of a relationship claim,
        or None if the kind is unknown."""
        about = claim["about"]
        kind = self.rules.get(about["kind"])
        if kind is None:
            return None
        if about["from"].get("element_uuid") == str(subject.uuid):
            side, other = "to", about["to"]
        else:
            side, other = "from", about["from"]
        allowed = kind.end_types(side)
        types = (set(other["types"]) if other.get("types") else set(ANY)) & allowed
        return side, other, types

    def _new_ends(self, subject, claims) -> None:
        """Propose the new elements relationships need, longest names first,
        so "Nixon" joins "Richard Nixon"."""
        if self.mode != "build-out":
            return
        wanted = []
        for claim in claims:
            if _cooccurrence(claim):
                continue
            found = self._other_end(subject, claim)
            if found is None:
                continue
            _side, other, types = found
            if self._resolve(other, types) is not None:
                continue
            type_ = _new_type(other, types)
            if type_ is not None:
                wanted.append((type_, other["name"]))
        wanted.sort(key=lambda w: -len(w[1].split()))
        for type_, name in wanted:
            self.new_element(type_, name, ref(subject))

    def _resolve(self, other: dict, types) -> dict | None:
        return self.resolver.find(other["name"], types & set(NODE_TYPES))

    def _relationship(self, subject, claim) -> None:
        found = self._other_end(subject, claim)
        if found is None:
            return
        side, other, types = found
        about = claim["about"]
        group = ref(subject)
        end = self._resolve(other, types)
        if end is not None and end["uuid"] == str(subject.uuid):
            return
        if self.mode == "evidence" and (
            end is None or end["uuid"] not in self.subjects
        ):
            return
        if end is None:
            if _cooccurrence(claim):
                return
            type_ = _new_type(other, types)
            if type_ is None:
                return
            end = match_name(other["name"], [type_], self.new_elements)
            if end is None:
                return
        ends = (ref(subject), end) if side == "to" else (end, ref(subject))
        kind = self.rules[about["kind"]]

        if "uuid" in end:
            existing = self._existing(ends, None if _cooccurrence(claim) else kind)
            for rel in existing:
                self.add(
                    ("source", str(rel.uuid)),
                    "add_source",
                    {"target": _rel_ref(rel)},
                    claim["ids"],
                    claim["scores"],
                    group,
                )
                date = about.get("date")
                if date and FULL_DATE.match(date) and rel.start_date is None:
                    self.add(
                        ("update", str(rel.uuid), "start_date"),
                        "update_field",
                        {
                            "target": _rel_ref(rel),
                            "field": "start_date",
                            "value": date,
                            "old": None,
                        },
                        claim["ids"],
                        claim["scores"],
                        group,
                    )
            if existing or self.mode == "evidence":
                return

        keys = [ref_key(e) for e in ends]
        if kind.undirected:
            keys.sort()
        payload = {"kind": kind.name, "from": ends[0], "to": ends[1]}
        date = about.get("date")
        if date:
            payload["date"] = date
            if FULL_DATE.match(date):
                payload["start_date"] = date
        self.add(
            ("relationship", kind.name, *keys),
            "add_relationship",
            payload,
            claim["ids"],
            claim["scores"],
            group,
        )

    def _existing(self, ends, kind):
        """Relationships of ``kind`` (any kind if None) between two elements
        in the database: from the first to the second, or either way for
        an undirected kind (or any kind)."""
        from hominy.relationship.models import Relationship

        a, b = (
            self.session.scalar(
                select(Element.id).where(Element.uuid == UUID(e["uuid"]))
            )
            for e in (ends[0], ends[1])
        )
        forward = (Relationship.from_id == a) & (Relationship.to_id == b)
        backward = (Relationship.from_id == b) & (Relationship.to_id == a)
        stmt = select(Relationship).order_by(Relationship.id)
        if kind is None:
            stmt = stmt.where(or_(forward, backward))
        else:
            stmt = stmt.where(
                Relationship.kind == kind.name,
                or_(forward, backward) if kind.undirected else forward,
            )
        return self.session.scalars(stmt).all()

    # The result

    def finish(self) -> tuple[list[dict], list[dict], list[dict]]:
        """``(items, findings, documents)``: each item with its
        ``confidence`` (``combine`` of its findings' scores; a new element
        takes that of the surest item needing it), and only the findings
        items use, renumbered."""
        for item in self.items:
            item["confidence"] = combine(item["scores"]) if item["scores"] else None
        for item in self.items:
            for end in _ends(item["payload"]):
                if "item" in end:
                    new = self.items[end["item"]]
                    new["confidence"] = max(
                        new["confidence"] or 0, item["confidence"] or 0
                    )
        used = sorted({i for item in self.items for i in item["finding_ids"]})
        renumber = {old: new for new, old in enumerate(used)}
        findings = [self.findings[i] for i in used]
        docs_used = sorted({f["document"] for f in findings})
        doc_number = {old: new for new, old in enumerate(docs_used)}
        for f in findings:
            f["document"] = doc_number[f["document"]]
        documents = [self.documents[i] for i in docs_used]
        items = []
        for item in self.items:
            ids = sorted(
                (renumber[i] for i in item["finding_ids"]),
                key=lambda i: -findings[i]["score"],
            )
            items.append(
                {
                    "operation": item["operation"],
                    "payload": item["payload"],
                    "confidence": item["confidence"],
                    "finding_ids": ids,
                }
            )
        return items, findings, documents


def _ends(payload: dict) -> list[dict]:
    return [
        payload[k] for k in ("from", "to", "target", "keep", "drop") if k in payload
    ]


def _cooccurrence(claim: dict) -> bool:
    return claim["about"].get("rule") is None and claim["about"]["kind"] == "related_to"


def _new_type(other: dict, types) -> str | None:
    """The type of a new element for a relationship end: the first of
    ``NODE_TYPES`` the entity label and the kind allow. An end spaCy didn't
    label must be capitalized and allow just one."""
    types = [t for t in NODE_TYPES if t in types]
    if not types:
        return None
    if other.get("label") is None and (
        len(types) != 1 or not other["name"][:1].isupper()
    ):
        return None
    return types[0]


def _rel_ref(rel) -> dict:
    """A relationship as a payload names it: "John Dean works_for Acme"."""
    a, b = rel.from_element, rel.to_element
    name = f"{ref(a)['name']} {rel.kind} {ref(b)['name']}"
    return {"uuid": str(rel.uuid), "name": name, "type": "relationship"}

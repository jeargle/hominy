"""Mine a document for what it says about one subject.

``mine`` runs every extractor over a ``Document`` and returns the findings
and the claims they add up to, as JSON-ready dicts (see
``hominy.mining.findings``). ``mine_element`` does the same for an element in
the database. Nothing is written to the database.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from hominy.mining import relations
from hominy.mining.dates import to_partial_date
from hominy.mining.document import Document
from hominy.mining.findings import BASE_WEIGHTS, Finding, claims, confidence
from hominy.mining.identifiers import find_identifiers
from hominy.mining.nlp import load_nlp
from hominy.mining.subject import Subject
from hominy.relationship.kinds import ANY, KINDS, Kind, clean_kind

#: The element types a spaCy entity label can stand for.
LABEL_TYPES: dict[str, frozenset[str]] = {
    "PERSON": frozenset({"person"}),
    "ORG": frozenset({"organization"}),
    "GPE": frozenset({"place"}),
    "LOC": frozenset({"place"}),
    "FAC": frozenset({"place", "organization"}),
    "EVENT": frozenset({"event"}),
}
#: Entity labels a subject of each type is recognized as.
SUBJECT_LABELS = {
    "person": {"PERSON"},
    "organization": {"ORG", "FAC"},
    "place": {"GPE", "LOC", "FAC"},
    "event": {"EVENT"},
}
#: Honorifics left out when comparing names.
TITLES = {
    "mr",
    "mrs",
    "ms",
    "miss",
    "dr",
    "prof",
    "sir",
    "dame",
    "lord",
    "lady",
    "sen",
    "senator",
    "rep",
    "gov",
    "governor",
    "president",
    "judge",
    "justice",
    "gen",
    "general",
    "col",
    "capt",
    "rev",
}
PERSON_PRONOUNS = {"he", "him", "she", "her", "they", "them"}
#: Words that are the speaker, in a line someone says.
FIRST_PERSON = {"i", "me", "my", "mine", "myself"}
#: Lowest fuzzy score (0-100) that counts as a mention.
FUZZY_THRESHOLD = 85
#: Longest snippet quoted for a finding.
MAX_SNIPPET = 400


@dataclass
class _Mention:
    start: int  # token indexes
    end: int
    extractor: str
    quality: float
    name: str


def mine(
    document: Document | str,
    subject: Subject,
    kinds: Iterable[str] | None = None,
    *,
    region: str | None = "US",
    rules: list[relations.Rule] | None = None,
    kind_rules: Mapping[str, Kind] | None = None,
    nlp=None,
    parsed=None,
) -> dict:
    """Findings about ``subject`` in ``document``.

    ``kinds`` limits relationship findings to those kinds (None: every kind
    with rules, and co-occurrence as ``related_to``). ``region`` reads phone
    numbers without a country code. ``rules`` are the relation rules
    (default: ``relations.load_rules()``) and ``kind_rules`` the kinds they
    are checked against (default: the built-in kinds). ``parsed`` is the
    document as ``parse`` gives it, to mine one document for several
    subjects without parsing it each time.

    Returns ``{"subject", "document", "kinds", "findings", "claims"}``.
    """
    if isinstance(document, str):
        document = Document(document)
    nlp = nlp or load_nlp()
    kind_set = {clean_kind(k) for k in kinds} if kinds else None
    kind_rules = kind_rules if kind_rules is not None else KINDS
    rules = rules if rules is not None else relations.load_rules()

    doc = parsed if parsed is not None else parse(document, nlp)
    miner = _Miner(doc, document, subject, kind_set, kind_rules)
    mentions = miner.mentions(nlp)
    miner.add_mentions(mentions)
    miner.add_identifiers(region)
    miner.add_entities(mentions)
    miner.add_dates()
    related = miner.add_relations(nlp, rules, mentions)
    if kind_set is None or "related_to" in kind_set:
        miner.add_cooccurrence(mentions, related)

    findings = sorted(miner.findings, key=lambda f: (f.start, f.end, f.type))
    return {
        "subject": subject.to_dict(),
        "document": document.metadata(),
        "kinds": sorted(kind_set) if kind_set else None,
        "findings": [f.to_dict() for f in findings],
        "claims": claims(findings),
    }


def mine_element(
    session,
    uuid: UUID | str,
    document: Document | str,
    kinds: Iterable[str] | None = None,
    *,
    nicks: Iterable[str] = (),
    **options,
) -> dict:
    """``mine`` for the element ``uuid``, its names and identifiers read from
    the database, with custom relationship kinds checked too. Unknown
    ``kinds`` raise ``InvalidValueError``. ``nicks`` are chat nicks that are
    the subject, besides its usernames.

    For a chat log, ``speaker_accounts`` in the result maps each nick to the
    accounts in the subject's projects it may be (see
    ``adapters.irc.speaker_accounts``)."""
    from hominy.main.api import InvalidValueError
    from hominy.mining.subject import load_subject
    from hominy.relationship.api import kind_rules

    rules = kind_rules(session)
    if kinds:
        unknown = sorted({clean_kind(k) for k in kinds} - set(rules))
        if unknown:
            raise InvalidValueError(f"unknown relationship kinds: {', '.join(unknown)}")
    try:
        subject = load_subject(session, uuid)
    except ValueError as e:
        raise InvalidValueError(str(e)) from None
    if nicks:
        subject.nicks = list(nicks)
    result = mine(document, subject, kinds, kind_rules=rules, **options)
    if not isinstance(document, str) and document.speakers():
        from hominy.main.api import get_element
        from hominy.main.models import Element
        from hominy.mining.adapters.irc import speaker_accounts

        projects = [p.uuid for p in get_element(session, Element, uuid).projects]
        result["speaker_accounts"] = speaker_accounts(
            session, document.speakers(), projects
        )
    return result


def parse(document: Document, nlp=None):
    """Run spaCy over the document, with every line a new sentence when the
    document says so (chat logs)."""
    nlp = nlp or load_nlp()
    if not document.sentence_per_line:
        return nlp(document.text)
    doc = nlp.make_doc(document.text)
    for token in doc[1:]:
        if not token.is_space and "\n" in doc[token.i - 1].text_with_ws:
            token.is_sent_start = True
    for _, component in nlp.pipeline:
        doc = component(doc)
    return doc


class _Miner:
    def __init__(self, doc, document, subject, kinds, kind_rules):
        self.doc = doc
        self.document = document
        self.subject = subject
        self.kinds = kinds
        self.kind_rules = kind_rules
        self.findings: list[Finding] = []
        self.subject_end = {"element_uuid": subject.uuid, "name": subject.name}

    # Helpers

    def add(self, type: str, extractor: str, start: int, end: int, score, about):
        """A finding at characters ``start:end``."""
        self.findings.append(
            Finding(
                type=type,
                extractor=extractor,
                start=start,
                end=end,
                text=self.document.text[start:end],
                score=score,
                about=about,
                snippet=self.snippet(start, end),
                location=self.document.locate(start),
            )
        )

    def sentence(self, start: int, end: int):
        span = self.doc.char_span(start, end, alignment_mode="expand")
        if span is None or len(span) == 0:
            return None
        return span[0].sent

    def snippet(self, start: int, end: int) -> str:
        sent = self.sentence(start, end)
        s, e = (sent.start_char, sent.end_char) if sent is not None else (start, end)
        if e - s > MAX_SNIPPET:
            half = max(0, (MAX_SNIPPET - (end - start)) // 2)
            s, e = max(s, start - half), min(e, end + half)
        return self.document.text[s:e].strip()

    def char_range(self, start: int, end: int) -> tuple[int, int]:
        """Token indexes -> character offsets."""
        span = self.doc[start:end]
        return span.start_char, span.end_char

    # Mentions of the subject

    def mentions(self, nlp) -> list[_Mention]:
        from spacy.matcher import PhraseMatcher
        from spacy.util import filter_spans

        matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
        for name in self.subject.names:
            matcher.add(name, [nlp.make_doc(name)])
        spans = filter_spans(
            [
                self.doc[s:e]
                for _, s, e in matcher(self.doc)
                # A one-word name must match its case: "Dean", not "dean".
                if e - s > 1 or self.doc[s:e].text in self.subject.names
            ]
        )
        found = [
            _Mention(s.start, s.end, "name-exact", 1.0, _matched_name(s, self.subject))
            for s in spans
        ]

        labels = SUBJECT_LABELS.get(self.subject.type)
        surnames = self._surnames()
        for ent in self.doc.ents:
            if labels is not None and ent.label_ not in labels:
                continue
            if any(m.start < ent.end and ent.start < m.end for m in found):
                continue
            name, score = _best_fuzzy(ent.text, self.subject.names)
            if score >= FUZZY_THRESHOLD:
                found.append(
                    _Mention(ent.start, ent.end, "name-fuzzy", score / 100, name)
                )
            elif ent.label_ == "PERSON" and _strip_titles(ent.text) in surnames:
                surname = _strip_titles(ent.text)
                found.append(
                    _Mention(ent.start, ent.end, "name-partial", 1.0, surnames[surname])
                )
        found += self._speaker_mentions(found)
        return sorted(found, key=lambda m: m.start)

    def _speaker_mentions(self, found: list[_Mention]) -> list[_Mention]:
        """In a chat log: the subject's nicks, and "I", "me" and "my" in the
        lines the subject says."""
        nicks = {n for n in self.document.speakers() if self.subject.speaks_as(n)}
        if not nicks:
            return []
        lowered = {n.lower() for n in nicks}
        result = []
        for token in self.doc:
            if any(m.start <= token.i < m.end for m in found):
                continue
            if token.lower_ in lowered:
                result.append(_Mention(token.i, token.i + 1, "nick", 1.0, token.text))
            elif token.lower_ in FIRST_PERSON:
                speaker = self.document.speaker_at(token.idx)
                if speaker in nicks:
                    result.append(
                        _Mention(token.i, token.i + 1, "speaker", 1.0, speaker)
                    )
        return result

    def _surnames(self) -> dict[str, str]:
        """For a person, last names of the multi-word names (lowercased),
        to the full name."""
        if self.subject.type != "person":
            return {}
        result = {}
        for name in self.subject.names:
            words = _strip_titles(name).split()
            if len(words) > 1:
                result.setdefault(words[-1], name)
        return result

    def add_mentions(self, mentions: list[_Mention]) -> None:
        for m in mentions:
            start, end = self.char_range(m.start, m.end)
            self.add(
                "mention",
                m.extractor,
                start,
                end,
                confidence(m.extractor, m.quality),
                {"element_uuid": self.subject.uuid, "name": m.name},
            )

    # Identifiers, entities, dates

    def add_identifiers(self, region: str | None) -> None:
        known = set(self.subject.identifiers)
        for m in find_identifiers(self.document.text, region):
            self.add(
                "identifier",
                m.extractor,
                m.start,
                m.end,
                confidence(m.extractor),
                {
                    "kind": m.kind,
                    "value": m.value,
                    "subject": (m.kind, m.value) in known,
                },
            )

    def add_entities(self, mentions: list[_Mention]) -> None:
        """People, organizations, places and events other than the subject
        (and not identifiers: "@handle" can look like an organization)."""
        identifiers = [
            (f.start, f.end) for f in self.findings if f.type == "identifier"
        ]
        for ent in self.doc.ents:
            if ent.label_ not in LABEL_TYPES:
                continue
            if any(m.start < ent.end and ent.start < m.end for m in mentions):
                continue
            if any(s < ent.end_char and ent.start_char < e for s, e in identifiers):
                continue
            self.add(
                "entity",
                "ner",
                ent.start_char,
                ent.end_char,
                confidence("ner"),
                _entity_end(ent),
            )

    def add_dates(self) -> None:
        self.dates: dict[int, set[str]] = {}  # sentence start -> dates in it
        base = self.document.retrieved_at
        for ent in self.doc.ents:
            if ent.label_ not in ("DATE", "TIME"):
                continue
            value = to_partial_date(ent.text, base)
            if value is None:
                continue
            self.dates.setdefault(ent.sent.start, set()).add(value)
            self.add(
                "date",
                "dateparser",
                ent.start_char,
                ent.end_char,
                confidence("dateparser"),
                {"value": value},
            )

    def sentence_date(self, sent) -> str | None:
        """The date of a sentence that names exactly one."""
        dates = self.dates.get(sent.start, set())
        return next(iter(dates)) if len(dates) == 1 else None

    # Relationships

    def add_relations(self, nlp, rules, mentions) -> set[tuple[int, str]]:
        """Pattern matches that involve the subject. Returns ``(sentence
        start, other end's name)`` for each, so co-occurrence skips them."""
        rules = [
            r
            for r in rules
            if (self.kinds is None or r.kind in self.kinds)
            and (r.kind in self.kind_rules or not self.kind_rules)
        ]
        related: set[tuple[int, str]] = set()
        if not rules:
            return related
        matcher, keys = relations.build_matcher(nlp, rules)
        best: dict[tuple, Finding] = {}
        for match_id, token_ids in matcher(self.doc):
            rule, xi, yi = keys[match_id]
            x_tok, y_tok = self.doc[token_ids[xi]], self.doc[token_ids[yi]]
            for x in [x_tok, *x_tok.conjuncts]:
                for y in [y_tok, *y_tok.conjuncts]:
                    finding = self._relation(rule, x, y, token_ids, mentions)
                    if finding is None:
                        continue
                    a = finding.about
                    key = (a["kind"], str(a["from"]), str(a["to"]), finding.snippet)
                    if key not in best or best[key].score < finding.score:
                        best[key] = finding
        for finding in best.values():
            self.findings.append(finding)
            a = finding.about
            other = a["to"] if a["from"] is self.subject_end else a["from"]
            sent = self.sentence(finding.start, finding.end)
            related.add((sent.start if sent else -1, other["name"].lower()))
        return related

    def _relation(self, rule, x, y, token_ids, mentions) -> Finding | None:
        x_end, x_quality = self._end(x, mentions)
        y_end, y_quality = self._end(y, mentions)
        if x_end is None or y_end is None:
            return None
        if (x_end is self.subject_end) == (y_end is self.subject_end):
            return None  # only relationships of the subject, with something else
        from_end, to_end = (y_end, x_end) if rule.reverse else (x_end, y_end)
        kind = self.kind_rules.get(rule.kind)
        if not self._allowed(kind, from_end, to_end):
            return None
        tokens = [self.doc[i] for i in token_ids] + [x, y]
        start = min(t.idx for t in tokens)
        end = max(t.idx + len(t) for t in tokens)
        sent = x.sent
        finding = Finding(
            type="relationship",
            extractor="dependency",
            start=start,
            end=end,
            text=self.document.text[start:end],
            score=confidence("dependency", x_quality * y_quality),
            about={
                "kind": rule.kind,
                "undirected": bool(kind and kind.undirected),
                "from": from_end,
                "to": to_end,
                "rule": rule.id,
                "date": self.sentence_date(sent),
            },
            snippet=self.snippet(start, end),
            location=self.document.locate(start),
        )
        return finding

    def _end(self, token, mentions) -> tuple[dict | None, float]:
        """One end of a matched relationship: the subject (via a mention or a
        pronoun that refers back to one), an entity, or a proper or common
        noun; with how sure the end is (0-1)."""
        for m in mentions:
            if m.start <= token.i < m.end:
                return self.subject_end, min(1.0, BASE_WEIGHTS[m.extractor] / 0.9)
        if token.lower_ in PERSON_PRONOUNS:
            if self._refers_to_subject(token, mentions):
                return self.subject_end, 0.6
            return None, 0
        if token.ent_type_:
            ent = next(e for e in self.doc.ents if e.start <= token.i < e.end)
            if ent.label_ not in LABEL_TYPES:
                return None, 0
            return _entity_end(ent), 1
        if token.pos_ == "PROPN":
            first = min(
                [token.i] + [c.i for c in token.lefts if c.dep_ in ("compound", "flat")]
            )
            name = self.doc[first : token.i + 1].text
            return {"name": name, "label": None, "types": None}, 0.8
        if token.pos_ == "NOUN":
            left = [c.i for c in token.lefts if c.dep_ in ("compound", "amod")]
            name = self.doc[min([token.i, *left]) : token.i + 1].text
            return {"name": name, "label": None, "types": None}, 0.5
        return None, 0

    def _refers_to_subject(self, pronoun, mentions) -> bool:
        """Whether the last person named before ``pronoun``, in its sentence
        or the one before, is the subject."""
        if self.subject.type != "person":
            return False
        sent = pronoun.sent
        window_start = sent.start
        if sent.start > 0:
            window_start = self.doc[sent.start - 1].sent.start
        people = [(m.end, True) for m in mentions] + [
            (e.end, False) for e in self.doc.ents if e.label_ == "PERSON"
        ]
        before = [
            (end, is_subject)
            for end, is_subject in people
            if window_start < end <= pronoun.i
        ]
        if not before:
            return False
        last = max(end for end, _ in before)
        return any(is_subject for end, is_subject in before if end == last)

    def _allowed(self, kind: Kind | None, from_end: dict, to_end: dict) -> bool:
        """Whether the kind can link the ends' types (unknown types: any)."""
        if kind is None:
            return True
        from_types = self._types(from_end)
        to_types = self._types(to_end)
        return any(kind.allows(f, t) for f in from_types for t in to_types)

    def _types(self, end: dict) -> Iterable[str]:
        if end is self.subject_end:
            return [self.subject.type]
        return end["types"] or ANY

    # Co-occurrence

    def add_cooccurrence(self, mentions, related: set[tuple[int, str]]) -> None:
        """A weak ``related_to`` between the subject and each other entity
        named in a sentence that names the subject."""
        best_in: dict[int, float] = {}
        for m in mentions:
            sent = self.doc[m.start].sent
            quality = min(1.0, BASE_WEIGHTS[m.extractor] / 0.9) * m.quality
            best_in[sent.start] = max(best_in.get(sent.start, 0), quality)
        seen = set()
        for ent in self.doc.ents:
            if ent.label_ not in LABEL_TYPES or ent.sent.start not in best_in:
                continue
            if any(m.start < ent.end and ent.start < m.end for m in mentions):
                continue
            key = (ent.sent.start, _entity_name(ent).lower())
            if key in related or key in seen:
                continue
            seen.add(key)
            self.add(
                "relationship",
                "cooccurrence",
                ent.start_char,
                ent.end_char,
                confidence("cooccurrence", best_in[ent.sent.start]),
                {
                    "kind": "related_to",
                    "undirected": True,
                    "from": self.subject_end,
                    "to": _entity_end(ent),
                    "rule": None,
                    "date": self.sentence_date(ent.sent),
                },
            )


def _entity_name(ent) -> str:
    """An entity's name without a leading "the": "White House"."""
    if len(ent) > 1 and ent[0].lower_ == "the":
        return ent[1:].text
    return ent.text


def _entity_end(ent) -> dict:
    return {
        "name": _entity_name(ent),
        "label": ent.label_,
        "types": sorted(LABEL_TYPES[ent.label_]),
    }


def _strip_titles(name: str) -> str:
    words = [w for w in name.lower().replace(".", " ").split() if w not in TITLES]
    return " ".join(words)


def _matched_name(span, subject: Subject) -> str:
    text = span.text.lower()
    return next((n for n in subject.names if n.lower() == text), span.text)


def _best_fuzzy(text: str, names: list[str]) -> tuple[str, float]:
    """The subject name ``text`` is most like, and how alike (0-100).
    Besides the whole-name score, a name whose words all appear in ``text``
    (or the other way round), both of two words or more, scores 95% of the
    token-set score: "John Wesley Dean III" for "John Dean"."""
    from rapidfuzz import fuzz

    text = _strip_titles(text)
    best = ("", 0.0)
    for name in names:
        plain = _strip_titles(name)
        score = fuzz.token_sort_ratio(text, plain)
        a, b = set(text.split()), set(plain.split())
        if min(len(a), len(b)) > 1 and (a <= b or b <= a):
            score = max(score, 0.95 * fuzz.token_set_ratio(text, plain))
        if score > best[1]:
            best = (name, score)
    return best

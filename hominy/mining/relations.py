"""Relation patterns: dependency rules that read a relationship kind off a
sentence ("X works for Y" -> ``works_for``).

Rules live in ``relations.json`` (and any extra files of the same form, for
custom kinds). Each rule has a ``kind``, and either a ``shape`` with the
words that trigger it, or a raw spaCy ``dependency`` pattern whose nodes
include ``x`` and ``y``. ``X --kind--> Y``, or ``Y --kind--> X`` with
``"reverse": true``. The shapes:

- ``verb_object``: X <lemma> Y ("X married Y"), and unless ``"passive":
  false``, Y was <lemma>ed by X ("Acme was founded by X").
- ``verb_prep``: X <lemma> <prep> Y ("X worked for Y", "X was born in Y").
- ``noun_prep``: X is/was/became the <noun> <prep> Y ("X is the head of Y"),
  or X, the <noun> <prep> Y ("X, counsel to Y,").
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

RULES_FILE = Path(__file__).with_name("relations.json")
SHAPES = ("verb_object", "verb_prep", "noun_prep")

_SUBJ = ["nsubj", "nsubjpass"]
_VERB_POS = ["VERB", "AUX"]


@dataclass(frozen=True)
class Rule:
    kind: str
    id: str
    reverse: bool
    patterns: tuple  # DependencyMatcher patterns, each with nodes x and y


def load_rules(paths: Iterable[Path | str] = ()) -> list[Rule]:
    """The built-in rules and those in ``paths``."""
    rules = []
    for path in [RULES_FILE, *paths]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = data["rules"] if isinstance(data, dict) else data
        for i, entry in enumerate(entries):
            rules.append(make_rule(entry, f"{Path(path).stem}-{i}"))
    return rules


def make_rule(entry: dict, default_id: str) -> Rule:
    """A ``Rule`` from one entry of a rules file; ``ValueError`` if it's
    malformed."""
    from hominy.relationship.kinds import clean_kind

    kind = clean_kind(entry.get("kind") or "")
    if not kind:
        raise ValueError(f"rule {default_id}: no kind")
    reverse = bool(entry.get("reverse", False))
    if "dependency" in entry:
        pattern = entry["dependency"]
        nodes = {node.get("RIGHT_ID") for node in pattern}
        if not {"x", "y"} <= nodes:
            raise ValueError(f"rule {default_id}: needs nodes named x and y")
        rule_id = entry.get("id") or default_id
        return Rule(kind, rule_id, reverse, (pattern,))

    shape = entry.get("shape")
    if shape not in SHAPES:
        raise ValueError(f"rule {default_id}: shape must be one of {SHAPES}")
    if shape == "noun_prep":
        words = [w.lower() for w in entry.get("nouns", [])]
    else:
        words = [w.lower() for w in entry.get("lemmas", [])]
    preps = [p.lower() for p in entry.get("preps", [])]
    if not words or (shape != "verb_object" and not preps):
        raise ValueError(f"rule {default_id}: missing words or preps")
    rule_id = entry.get("id") or f"{kind}:{shape}:{words[0]}"
    if shape == "verb_object":
        patterns = _verb_object(words, entry.get("passive", True))
    elif shape == "verb_prep":
        patterns = _verb_prep(words, preps)
    else:
        patterns = _noun_prep(words, preps)
    return Rule(kind, rule_id, reverse, tuple(patterns))


def _node(left: str, right: str, attrs: dict, op: str = ">") -> dict:
    return {"LEFT_ID": left, "REL_OP": op, "RIGHT_ID": right, "RIGHT_ATTRS": attrs}


def _verb(lemmas: list[str]) -> dict:
    return {"RIGHT_ID": "verb", "RIGHT_ATTRS": {"LEMMA": {"IN": lemmas}}}


def _verb_object(lemmas: list[str], passive: bool) -> list[list[dict]]:
    active = [
        _verb(lemmas),
        _node("verb", "x", {"DEP": "nsubj"}),
        _node("verb", "y", {"DEP": "dobj"}),
    ]
    if not passive:
        return [active]
    by = [
        _verb(lemmas),
        _node("verb", "y", {"DEP": "nsubjpass"}),
        _node("verb", "agent", {"DEP": "agent"}),
        _node("agent", "x", {"DEP": "pobj"}),
    ]
    return [active, by]


def _verb_prep(lemmas: list[str], preps: list[str]) -> list[list[dict]]:
    return [
        [
            _verb(lemmas),
            _node("verb", "x", {"DEP": {"IN": _SUBJ}}),
            _node("verb", "prep", {"DEP": "prep", "LOWER": {"IN": preps}}),
            _node("prep", "y", {"DEP": "pobj"}),
        ]
    ]


def _noun_prep(nouns: list[str], preps: list[str]) -> list[list[dict]]:
    role = {"LOWER": {"IN": nouns}}
    tail = [
        _node("noun", "prep", {"DEP": "prep", "LOWER": {"IN": preps}}),
        _node("prep", "y", {"DEP": "pobj"}),
    ]
    copula = [
        {
            "RIGHT_ID": "verb",
            "RIGHT_ATTRS": {"LEMMA": {"IN": ["be", "become", "remain"]}},
        },
        _node("verb", "x", {"DEP": "nsubj"}),
        _node("verb", "noun", {"DEP": {"IN": ["attr", "oprd"]}, **role}),
        *tail,
    ]
    appos = [
        {"RIGHT_ID": "x", "RIGHT_ATTRS": {"POS": {"IN": ["PROPN", "PRON", "NOUN"]}}},
        _node("x", "noun", {"DEP": "appos", **role}),
        *tail,
    ]
    return [copula, appos]


def build_matcher(nlp, rules: Iterable[Rule]):
    """A DependencyMatcher for ``rules``, and what each match id stands for:
    ``{key: (rule, x node index, y node index)}``."""
    from spacy.matcher import DependencyMatcher

    matcher = DependencyMatcher(nlp.vocab)
    keys = {}
    for r, rule in enumerate(rules):
        for p, pattern in enumerate(rule.patterns):
            key = f"{r}:{p}:{rule.id}"
            matcher.add(key, [pattern])
            keys[nlp.vocab.strings[key]] = (
                rule,
                _node_index(pattern, "x"),
                _node_index(pattern, "y"),
            )
    return matcher, keys


def _node_index(pattern: list[dict], name: str) -> int:
    return next(i for i, node in enumerate(pattern) if node["RIGHT_ID"] == name)

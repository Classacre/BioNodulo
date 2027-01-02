"""Search the node catalogue by words, for the assistant.

A query is a few words in any order, and each may stand anywhere in what the
catalogue says of a step. The steps that have all of them are found, the best
first; when none has, those that have the most of them, with the words each
of them lacks. A step that the query calls by its name is found either way.
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from functools import lru_cache
from typing import Any, NamedTuple

#: Where a word stands, the best place first: id and name, aliases, then description and category (and DOI).
_PLACES = (3.0, 2.0, 1.0)
_TEXT = _PLACES[-1]
#: How a word stands there: as it is, in another form (trimming, trim), at the start or end of a longer one
#: (qc in fastqc), or inside one. Less than a place apart, so a better place always counts for more.
_WHOLE, _FORM, _EDGE, _INSIDE = 0.9, 0.7, 0.4, 0.1
#: A shorter word is looked for inside others only at their ends ("qc"), and one letter only as a word ("r").
_INSIDE_MIN_LENGTH = 4
#: Words that say nothing about a step.
_FILLERS = frozenset(
    "a an and as at by do for from how i in into is it my of on or that the this to using via want which with "
    "doi node nodes step steps tool tools".split()
)
_IRREGULAR = {"analyses": "analysis", "indices": "index", "matrices": "matrix"}
_ENDINGS = re.compile(
    r"(?:iz(?:ation|ing|er|ed|e)|at(?:ion|ing|or|ed|e)|ification|ify|ical|etic|ment|ing|ion|ic|er|ed|y|e)$"
)
_DOI = re.compile(r"(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)", re.IGNORECASE)
_PARTS = re.compile(r"[^\W_]+")
_WORDS = re.compile(r"[^\W_]+(?:[-_./]+[^\W_]+)*")


class Found(NamedTuple):
    """The steps a query finds, the best first, and the words that those of them lack that have not all."""

    ids: list[str]
    lacking: dict[str, list[str]]


@lru_cache(maxsize=32768)
def _singular(word: str) -> str:
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


@lru_cache(maxsize=32768)
def _stem(word: str) -> str:
    """The word without the endings that only make another form of it; at least four letters stay."""
    while (ending := _ENDINGS.search(word)) is not None and ending.start() >= 4:
        word = word[:ending.start()]
    # trimming is trim, not trimm
    return word[:-1] if len(word) > 4 and word[-1] == word[-2] and word[-1] not in "aeiouls" else word


def _words(texts: Iterable[str]) -> frozenset[str]:
    """The words of some texts, in the singular; those of "RNA-seq" are rna, seq and rnaseq."""
    found: set[str] = set()
    for word in (word for text in texts for word in _WORDS.findall(text.lower())):
        parts = _PARTS.findall(word)
        found.update(map(_singular, parts))
        if len(parts) > 1:
            found.add(_singular("".join(parts)))
    return frozenset(found)


def _one_line(text: str) -> str:
    """A name, an id or a query as it is compared as a whole: its words in the singular, whatever stands between."""
    return " ".join(_singular(part) for part in _PARTS.findall(text.lower()))


class _Step:
    """What the catalogue says of a step, as the search reads it."""

    def __init__(self, node_id: str, meta: Mapping[str, Any]) -> None:
        name = str(meta.get("display_name") or "")
        aliases = [str(alias) for alias in meta.get("search_aliases") or []]
        self.names = {_one_line(node_id), _one_line(name)} - {""}
        self.aliases = set(map(_one_line, aliases))
        self.places = (
            _words((node_id, name)),
            _words(aliases),
            _words((str(meta.get("description") or ""), str(meta.get("category") or ""))),
        )
        self.dois = [str(doi).lower() for doi in meta.get("citation_dois") or []]
        self.stands_back = any(meta.get(flag) for flag in ("hidden", "visual_only", "deprecated"))


class _Word:
    """One word of a query, and how well it goes with each word of the catalogue."""

    def __init__(self, written: str, vocabulary: Iterable[str]) -> None:
        self.written = written
        doi = _DOI.fullmatch(written)
        self.doi = doi.group(1).lower().rstrip(".,;") if doi else ""
        parts = [] if doi else [_singular(part) for part in _PARTS.findall(written.lower())]
        self.parts = [self._likeness(part, vocabulary) for part in parts]
        self.joined = self._likeness("".join(parts), vocabulary) if len(parts) > 1 else None
        self.says_something = bool(self.doi or parts)

    @staticmethod
    def _likeness(word: str, vocabulary: Iterable[str]) -> dict[str, float]:
        stem = _stem(word)
        likeness: dict[str, float] = {}
        for other in vocabulary:
            if other == word:
                likeness[other] = _WHOLE
            elif _stem(other) == stem:
                likeness[other] = _FORM
            elif len(word) > 1 and (other.startswith(word) or other.endswith(word)):
                likeness[other] = _EDGE if len(word) > 2 else _INSIDE
            elif len(word) >= _INSIDE_MIN_LENGTH and word in other:
                likeness[other] = _INSIDE
        return likeness

    def value_in(self, step: _Step) -> float:
        """Where and how well the step has this word; 0 when it has not."""
        if self.doi:
            return _TEXT + _WHOLE if any(self.doi in doi for doi in step.dois) else 0.0
        value = min((self._best(part, step) for part in self.parts), default=0.0)
        return max(value, self._best(self.joined, step)) if self.joined is not None else value

    @staticmethod
    def _best(likeness: dict[str, float], step: _Step) -> float:
        for value, words in zip(_PLACES, step.places):
            likest = max((likeness[word] for word in likeness.keys() & words), default=0.0)
            # A running text has too many words for a part of one to say much.
            if likest > (_INSIDE if value == _TEXT else 0.0):
                return value + likest
        return 0.0


class NodeSearch:
    """The catalogue (``NodeRegistry.object_info()``), read once for any number of queries."""

    def __init__(self, catalogue: Mapping[str, Any]) -> None:
        self.catalogue = catalogue
        self._steps = {node_id: _Step(node_id, meta or {}) for node_id, meta in catalogue.items()}
        self._vocabulary = frozenset().union(*(words for step in self._steps.values() for words in step.places))

    def find(self, query: str, among: Collection[str] | None = None) -> Found:
        """The steps with every word of ``query``, or with the most of them; only those of ``among`` when it is given.

        First the step that is called like the whole query, then those with all words in their id and name, then a step
        that the query names among other words, then by where the words stand. Of steps that do equally well one that is
        hidden, only drawn or withdrawn comes last.
        """
        written = list(dict.fromkeys(query.split()))
        telling = [word for word in written if word.lower().strip(".,;:") not in _FILLERS]
        wanted = [word for text in telling or written if (word := _Word(text, self._vocabulary)).says_something]
        whole = _one_line(query)
        ranked: list[tuple[tuple[Any, ...], str]] = []
        lacking: dict[str, list[str]] = {}
        named: set[str] = set()
        for node_id, step in self._steps.items():
            if among is not None and node_id not in among:
                continue
            values = [word.value_in(step) for word in wanted]
            if not any(values):
                continue
            if lacks := [word.written for word, value in zip(wanted, values) if not value]:
                lacking[node_id] = lacks
            is_named = any(f" {name} " in f" {whole} " for name in step.names)
            if is_named:
                named.add(node_id)
            order = 0 if whole in step.names else 1 if min(values) > _PLACES[0] else 2
            worth = sum(values) + (_WHOLE if whole in step.aliases else 0.0)
            ranked.append(((order, not is_named, -round(worth, 3), step.stands_back, node_id), node_id))
        ids = [node_id for _, node_id in sorted(ranked)]
        complete = [node_id for node_id in ids if node_id not in lacking]
        if complete:
            found = complete + [node_id for node_id in ids if node_id in named and node_id in lacking]
        else:
            fewest = min(map(len, lacking.values()), default=0)
            found = [node_id for node_id in ids if node_id in named]
            found += [node_id for node_id in ids if node_id not in named and len(lacking[node_id]) == fewest]
        return Found(found, {node_id: lacking[node_id] for node_id in found if node_id in lacking})


_latest: NodeSearch | None = None


def search_of(catalogue: Mapping[str, Any]) -> NodeSearch:
    """The search over this catalogue.

    Reading a catalogue takes a few hundred milliseconds, so the last one is kept: a registry hands out the same
    object until a step is added to it or taken from it.
    """
    global _latest
    search = _latest
    if search is None or search.catalogue is not catalogue:
        search = _latest = NodeSearch(catalogue)
    return search

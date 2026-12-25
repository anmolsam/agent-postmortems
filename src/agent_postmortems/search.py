"""Small-corpus similarity search over local incident text."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from .repository import Postmortem, Repository

STOP = frozenset(
    """a an and are as at be been being by can did do does during each error for from
    had has have here how if in into is it its log message no of on or our out should
    that the their them then these they this to was we were when where which while
    will with would you your summary timeline root cause detection resolution
    prevention test traceback line file exception after before again instead
    even two four same new also""".split()
)
NOISE = re.compile(
    r"(?:[a-zA-Z]:)?[/\\](?:[^\s/\\]+[/\\])+[^\s]*"
    r"|\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{8,}\b"
)


def _words(text: str) -> list[str]:
    text = NOISE.sub(" ", unicodedata.normalize("NFKC", text))
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    words = re.findall(r"[^\W\d_]+", text.casefold())
    return [word for word in words if len(word) > 1 and word not in STOP]


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    if len(word) > 6 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    return word


def _terms(text: str) -> list[str]:
    return [_stem(word) for word in _words(text)]


@dataclass(frozen=True)
class Match:
    id: str
    title: str
    score: float
    matched_terms: list[str]
    prevention_rule: str
    regression_test: str


def _document(record: Postmortem) -> tuple[Counter[str], set[str]]:
    tags = set(_terms(" ".join(record.tags)))
    counts = Counter(_terms(record.body))
    for text, weight in (
        (record.title, 3),
        (record.root_cause, 3),
        (record.blast_radius, 1),
        (record.prevention_rule, 2),
        (" ".join(record.affected), 2),
    ):
        counts.update(_terms(text) * weight)
    counts.update({tag: 4 for tag in tags})
    return counts, tags


def search(
    repo: Repository, query: str, *, limit: int = 5, threshold: float = 0.1
) -> list[Match]:
    """Rank shared terms by TF-IDF cosine, query coverage and explicit tag overlap."""
    if limit < 1:
        raise ValueError("limit must be a positive integer")
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between 0 and 1")
    words = _words(query)
    query_terms = Counter(map(_stem, words))
    if not query_terms or not repo.incidents:
        return []
    documents = [_document(record) for record in repo.incidents]
    frequency: Counter[str] = Counter()
    for counts, _ in documents:
        frequency.update(counts.keys())

    def vector(terms: Counter[str]) -> dict[str, float]:
        weights = {
            term: (1 + math.log(count))
            * (1 + math.log((1 + len(documents)) / (1 + frequency[term])))
            for term, count in terms.items()
        }
        norm = math.sqrt(math.fsum(w * w for w in weights.values()))
        return {key: value / norm for key, value in weights.items()}

    # Unknown words in a trace have no discriminating power in this collection.
    known = Counter({word: n for word, n in query_terms.items() if word in frequency})
    if not known:
        return []
    labels = {_stem(word): word for word in words}
    query_vector = vector(known)
    matches = []
    for record, (counts, tags) in zip(repo.incidents, documents, strict=True):
        shared = sorted(known.keys() & counts.keys())
        if not shared:
            continue
        document = vector(counts)
        cosine = math.fsum(query_vector[t] * document[t] for t in shared)
        coverage = len(shared) / len(known)
        tag_overlap = len(known.keys() & tags) / len(known)
        score = round(0.7 * cosine + 0.2 * coverage + 0.1 * tag_overlap, 6)
        if score >= threshold:
            matches.append(
                Match(
                    record.id,
                    record.title,
                    score,
                    sorted(labels[t] for t in shared),
                    record.prevention_rule,
                    record.regression_test,
                )
            )
    # The collection is in numeric order, which breaks ties deterministically.
    return sorted(matches, key=lambda match: -match.score)[:limit]

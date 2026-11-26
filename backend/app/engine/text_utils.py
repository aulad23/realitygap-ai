"""Text helpers: sentence segmentation with offsets, entity keys, similarity."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .vocabulary import DETERMINERS, LEGAL_SUFFIXES

_ABBREVIATIONS = frozenset(
    {"inc", "ltd", "corp", "co", "llc", "plc", "e.g", "i.e", "etc", "vs", "approx", "no",
     "mr", "mrs", "ms", "dr", "st", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
     "sept", "oct", "nov", "dec", "est", "fig", "u.s", "u.k", "u.s.a", "ca", "rev", "v",
     "vol", "max", "min", "dept", "intl", "jr", "sr", "nos", "op", "cf"}
)
_BOUNDARY = re.compile(r"[.!?]+[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9À-ſ])")


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    text: str


def iter_lines(text: str) -> list[Span]:
    """Split text into non-empty lines, returning stripped spans with exact offsets."""
    out: list[Span] = []
    pos = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        stripped = line.strip()
        if stripped:
            lead = len(line) - len(line.lstrip())
            s = pos + lead
            out.append(Span(s, s + len(stripped), stripped))
        pos += len(raw)
    return out


def split_sentences(text: str, offset: int = 0) -> list[Span]:
    """Split a line/paragraph into sentences, skipping common abbreviations and decimals."""
    out: list[Span] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        before = text[start:m.start() + 1]
        last_word = re.search(r"([A-Za-z.]+)\.$", before.rstrip("\"')]!?"))
        if last_word and last_word.group(1).lower().rstrip(".") in _ABBREVIATIONS:
            continue
        # single capital initials ("J. Smith")
        if re.search(r"(?:^|\s)[A-Z]\.$", before):
            continue
        end = m.end()
        seg = text[start:end]
        s = seg.strip()
        if s:
            lead = len(seg) - len(seg.lstrip())
            out.append(Span(offset + start + lead, offset + start + lead + len(s), s))
        start = end
    seg = text[start:]
    s = seg.strip()
    if s:
        lead = len(seg) - len(seg.lstrip())
        out.append(Span(offset + start + lead, offset + start + lead + len(s), s))
    return out


_TOKEN = re.compile(r"[A-Za-z0-9À-ɏ]+")


def entity_tokens(name: str) -> list[str]:
    """Normalised tokens of an entity name: casefolded, punctuation-free, no legal suffix.

    Variant markers ("Pro", "Max", "2") are kept: "Model X" and "Model X Pro" differ.
    """
    t = name.casefold().replace("&", " and ").replace("'s ", " ")
    t = re.sub(r"'s$", "", t)
    toks = _TOKEN.findall(t)
    while toks and toks[0] in DETERMINERS:
        toks = toks[1:]
    while len(toks) > 1 and toks[-1] in LEGAL_SUFFIXES:
        toks = toks[:-1]
    return toks


def entity_key(name: str) -> str:
    return " ".join(entity_tokens(name))


_ALIAS_STOP = frozenset({"of", "the", "and", "for", "de", "la", "in"})


def topic_aliases(topic: str) -> list[str]:
    """Keys that refer to the topic entity: full key plus distinctive token suffixes."""
    toks = entity_tokens(topic)
    aliases = [" ".join(toks)] if toks else []
    for i in range(1, len(toks)):
        suf = toks[i:]
        if suf[0] in _ALIAS_STOP:
            continue
        if len(suf) >= 2 or (len(suf[0]) >= 4 and suf[0].isalpha()):
            aliases.append(" ".join(suf))
    return aliases


def contains_seq(hay: list[str], needle: list[str]) -> int:
    """Index of the first occurrence of ``needle`` as a contiguous token run, else -1."""
    n = len(needle)
    if n == 0 or n > len(hay):
        return -1
    for i in range(len(hay) - n + 1):
        if hay[i:i + n] == needle:
            return i
    return -1


def tokens_for_similarity(text: str) -> set[str]:
    return set(_TOKEN.findall(text.casefold()))


def jaccard(a: str, b: str) -> float:
    ta, tb = tokens_for_similarity(a), tokens_for_similarity(b)
    if not ta and not tb:
        return 1.0
    return len(ta & tb) / len(ta | tb)


def snake_case(phrase: str) -> str:
    toks = _TOKEN.findall(phrase.casefold())
    return "_".join(toks)

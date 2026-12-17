# This file is part of Prometheus
# https://inl.gov/super-intelligence/prometheus/
#
# Copyright 2026 Battelle Energy Alliance, LLC
# All rights reserved, see NOTICE.txt for full restrictions
# https://github.com/idaholab/prometheus_core/blob/main/NOTICE.txt
#
# Licensed under the MIT License, please see LICENSE for details
# https://github.com/idaholab/prometheus_core/blob/main/LICENSE
#
# SPDX-License-Identifier: MIT

"""Keyword search of the knowledge base for the Prometheus CAD Agent.

The knowledge base holds reference CAD models, one folder per model:
``knowledge_base/<component type>/<model>/``, each with a README.md that opens
with a title and a one-paragraph summary. The search is deliberately basic: it
matches words, not meanings.

1. The query is split into keywords. Common English words and generic ones
   ("model", "build", "CAD", "similar", "knowledge base", ...) are dropped, and
   plurals are folded ("exchangers" -> "exchanger").
2. A keyword counts for a model when it is in the model's folder names or its
   README title or summary, or when it appears at least ``MIN_HITS`` times in
   the model's text files. A word used once in passing, such as "box" in
   "bounding box", does not make a model about boxes.
3. A model is related when more than half of the keywords count for it. Related
   models are ranked by keywords in the name, title and summary, then by
   keywords anywhere, then by total hits. The best ``MAX_RESULTS`` come back,
   each with the lines that match best.

Nothing here talks to the platform, so it is fast to unit-test. ``agent.py``
wires ``search`` into the ``cad_search_knowledge_base`` skill.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

KNOWLEDGE_BASE_DIR = Path(__file__).resolve().parent / "knowledge_base"
MAX_RESULTS = 3  # models returned at most
MIN_HITS = 3  # occurrences that make a keyword count outside the name and summary
CONTEXT_LINES = 5  # best-matching lines returned per model
MAX_LINE = 160  # characters kept of each context line
MAX_SUMMARY = 500  # characters kept of the README summary

# Inside a model folder, only text files are read; generated files, virtual
# environments and local copies of reference documents are skipped.
TEXT_SUFFIXES = frozenset(
    {".md", ".txt", ".rst", ".py", ".toml", ".json", ".yaml", ".yml", ".cfg", ".ini", ".csv"}
)
SKIP_DIRS = frozenset({"__pycache__", "output", "build", "node_modules", "ref", "refs"})
MAX_FILE_BYTES = 2_000_000

# Words that say nothing about which model is wanted. Plurals are folded before
# the lookup, so singular forms suffice.
STOPWORDS = frozenset(
    """
    a about above after again against all already also am an and another any anything are
    aren around as at available be because been before being below between both but by can
    cannot could did didn do does doesn doing don during each either else etc even ever every
    few for from further get getting give go going got had has have having he her here him his
    how however i if in into is isn it its itself just know let like ll made many may me might
    more most much must my need needed no nor not now of off on once one only onto or other
    our out over own per please re really same see seen shall she should show so some such
    than that the their them then there these they thing this those though through to too try
    trying under until up upon us use used using ve very via want wanted was we were what
    whatever when where whether which while who whom whose why will with within without would
    yes yet you your
    build building built cad check collection component create created creating database
    design designed designing drawing example exist existing file find found generate
    generated generating geometry help kb kind knowledge library look looking make making
    model modeled modeling modelled modelling new object parametric part piece reference
    related repository search searching shape similar something sort step type
    """.split()
)

_WORD = re.compile(r"[a-z0-9]+")
_KNOWLEDGE_BASE = re.compile(r"knowledge[\s_-]*base", re.IGNORECASE)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


class KnowledgeBaseError(ValueError):
    """A user-facing problem with a search (no keywords, no knowledge base)."""


@dataclass(frozen=True)
class Match:
    """One related model."""

    path: str  # the model folder, e.g. "knowledge_base/heat_exchangers/ABTR_IHX"
    title: str  # the README title
    summary: str  # the README's first paragraph
    matched_terms: dict[str, int]  # keyword -> occurrences in the model's text files
    score: float  # share of the query keywords that count for this model, 0 to 1
    context: list[str]  # the best-matching lines, as "file:line: text"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SearchResult:
    query_terms: list[str]  # the keywords searched for
    entries_searched: int  # model folders in the knowledge base
    matches: list[Match]  # related models, best first

    @property
    def message(self) -> str:
        if not self.matches:
            return "There are no related models in the knowledge base."
        found = "; ".join(f"{m.path} ({m.title})" for m in self.matches)
        if len(self.matches) == 1:
            return f"There is 1 related model in the knowledge base: {found}."
        return (
            f"There are {len(self.matches)} related models in the knowledge base, "
            f"best match first: {found}."
        )


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------


def _stem(word: str) -> str:
    """Fold simple English plurals: exchangers -> exchanger, boxes -> box,
    assemblies -> assembly. Words ending in ss, us or is are left alone."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _words(text: str) -> list[str]:
    """The words of ``text``, lower case, plurals folded."""
    return [_stem(w) for w in _WORD.findall(text.lower())]


def query_terms(query: str) -> list[str]:
    """The keywords of a query, in order, without repeats."""
    terms: list[str] = []
    for word in _WORD.findall(_KNOWLEDGE_BASE.sub(" ", query).lower()):
        if len(word) < 2 or word in STOPWORDS:
            continue
        term = _stem(word)
        if term not in STOPWORDS and term not in terms:
            terms.append(term)
    return terms


# ---------------------------------------------------------------------------
# Model folders
# ---------------------------------------------------------------------------


def _skipped_dir(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS or name.endswith(".egg-info")


def find_entries(root: Path = KNOWLEDGE_BASE_DIR) -> list[Path]:
    """The model folders: ``<root>/<component type>/<model>/``."""
    return sorted(
        model
        for kind in root.iterdir()
        if kind.is_dir() and not _skipped_dir(kind.name)
        for model in kind.iterdir()
        if model.is_dir() and not _skipped_dir(model.name)
    )


def _text_files(entry: Path) -> list[Path]:
    """The text files of a model folder: README.md first, then the other
    documents, then code."""
    found = []
    for dirpath, dirnames, filenames in os.walk(entry):
        dirnames[:] = [d for d in dirnames if not _skipped_dir(d)]
        for name in filenames:
            path = Path(dirpath) / name
            if name.startswith(".") or path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            try:
                if path.stat().st_size <= MAX_FILE_BYTES:
                    found.append(path)
            except OSError:
                continue
    return sorted(found, key=lambda p: (_file_rank(p.relative_to(entry)), p.as_posix()))


def _file_rank(relative: Path) -> int:
    if relative.as_posix() == "README.md":
        return 0
    return 1 if relative.suffix.lower() in {".md", ".txt", ".rst"} else 2


def _plain(markdown: str) -> str:
    """Markdown inline text without links, bold or code marks."""
    return _LINK.sub(r"\1", markdown).replace("**", "").replace("`", "").strip()


def _title_and_summary(entry: Path) -> tuple[str, str]:
    """The README's first ``# `` heading and its first paragraph of plain text."""
    try:
        lines = (entry / "README.md").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return entry.name, ""
    title = next((_plain(line[2:]) for line in lines if line.startswith("# ")), entry.name)
    paragraph: list[str] = []
    in_code = False
    for line in lines:
        text = line.strip()
        if text.startswith("```"):
            in_code = not in_code
            if paragraph:
                break
            continue
        if in_code or not text or text.startswith(("#", "|", "---", "<!--")):
            if paragraph:
                break
            continue
        paragraph.append(text)
    summary = _plain(" ".join(paragraph))
    if len(summary) > MAX_SUMMARY:
        summary = summary[: MAX_SUMMARY - 1].rstrip() + "…"
    return title, summary


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def search(
    query: str, root: Path = KNOWLEDGE_BASE_DIR, max_results: int = MAX_RESULTS
) -> SearchResult:
    """The models of the knowledge base related to ``query``, best first."""
    terms = query_terms(query)
    if not terms:
        raise KnowledgeBaseError(
            "The query has no keywords to search for. Name the component, "
            "e.g. 'intermediate heat exchanger' or 'IHX'."
        )
    if not root.is_dir():
        raise KnowledgeBaseError(f"The knowledge base folder {root} is missing.")

    wanted = set(terms)
    needed = len(terms) // 2 + 1  # more than half of the keywords
    entries = find_entries(root)
    ranked = []
    for entry in entries:
        title, summary = _title_and_summary(entry)
        in_card = set(_words(f"{entry.parent.name} {entry.name} {title} {summary}")) & wanted
        hits: Counter[str] = Counter()
        lines = []  # (keywords in the line, file rank, file, line number, text)
        for path in _text_files(entry):
            relative = path.relative_to(entry)
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                found = [w for w in _words(line) if w in wanted]
                if found:
                    hits.update(found)
                    lines.append((set(found), _file_rank(relative), relative.as_posix(), number, line))

        matched = [t for t in terms if t in in_card or hits[t] >= MIN_HITS]
        if len(matched) < needed:
            continue
        keys = set(matched)
        best = sorted(
            (item for item in lines if item[0] & keys),
            key=lambda item: (-len(item[0] & keys), item[1], item[2], item[3]),
        )
        match = Match(
            path=f"{root.name}/{entry.relative_to(root).as_posix()}",
            title=title,
            summary=summary,
            matched_terms={t: hits[t] for t in matched},
            score=round(len(matched) / len(terms), 2),
            context=[
                f"{file}:{number}: {text.strip()[:MAX_LINE]}"
                for _found, _rank, file, number, text in best[:CONTEXT_LINES]
            ],
        )
        rank_key = (-len(in_card & keys), -len(matched), -sum(hits[t] for t in matched), match.path)
        ranked.append((rank_key, match))

    ranked.sort(key=lambda pair: pair[0])
    return SearchResult(
        query_terms=terms,
        entries_searched=len(entries),
        matches=[match for _key, match in ranked[:max_results]],
    )

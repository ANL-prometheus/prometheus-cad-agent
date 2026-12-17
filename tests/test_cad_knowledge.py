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

"""Tests for the keyword search of the knowledge base.

Most tests build a small knowledge base in a temporary folder, so they pin the
search rules; the last ones check the real knowledge_base/ shipped with the agent.
"""

import pytest

import cad_knowledge as kb

EXAMPLE = (
    "I'm building a model of an IHX heat exchanger and want to see if there are "
    "similar models in the knowledge base"
)


def _model(root, folder, readme, files=None):
    """Write one model folder: a README.md plus optional extra files."""
    entry = root / folder
    entry.mkdir(parents=True)
    (entry / "README.md").write_text(readme, encoding="utf-8")
    for name, text in (files or {}).items():
        path = entry / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return entry


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "knowledge_base"
    _model(
        root,
        "heat_exchangers/sodium_ihx",
        "# Sodium IHX\n\nIntermediate heat exchanger (IHX) of a sodium-cooled fast reactor.\n",
        {"ihx/geometry.py": "baffle = 1\nbaffle_pitch = 2\nbaffle_cut = 3\n"},
    )
    _model(
        root,
        "heat_exchangers/steam_generator",
        "# PWR steam generator\n\nU-tube steam generator of a pressurized water reactor: a heat "
        "exchanger between the primary and secondary loops.\n",
    )
    _model(root, "fuel/pwr_assembly", "# PWR fuel assembly\n\nA 17x17 fuel assembly with guide tubes.\n")
    return root


# ---------------------------------------------------------------------------
# Keywords
# ---------------------------------------------------------------------------


def test_query_terms_drop_filler_and_fold_plurals():
    assert kb.query_terms(EXAMPLE) == ["ihx", "heat", "exchanger"]
    assert kb.query_terms("Heat exchangers, HEAT EXCHANGER!") == ["heat", "exchanger"]
    assert kb.query_terms("boxes, assemblies, branches, glasses, axis") == [
        "box", "assembly", "branch", "glass", "axis",
    ]
    assert kb.query_terms("find similar models in the knowledge base") == []


# ---------------------------------------------------------------------------
# Matching and ranking
# ---------------------------------------------------------------------------


def test_finds_the_closest_model_first(root):
    result = kb.search(EXAMPLE, root=root)

    assert result.query_terms == ["ihx", "heat", "exchanger"]
    assert result.entries_searched == 3
    # The IHX has all three keywords in its name and summary; the steam generator has
    # "heat exchanger" in its folder name; the fuel assembly has none.
    assert [m.path for m in result.matches] == [
        "knowledge_base/heat_exchangers/sodium_ihx",
        "knowledge_base/heat_exchangers/steam_generator",
    ]
    assert [m.score for m in result.matches] == [1.0, 0.67]
    assert result.message == (
        "There are 2 related models in the knowledge base, best match first: "
        "knowledge_base/heat_exchangers/sodium_ihx (Sodium IHX); "
        "knowledge_base/heat_exchangers/steam_generator (PWR steam generator)."
    )


def test_no_related_models(root):
    result = kb.search("centrifugal pump impeller", root=root)

    assert result.matches == []
    assert result.message == "There are no related models in the knowledge base."


def test_more_than_half_of_the_keywords_must_count(root):
    # sodium_ihx has "sodium" but not "pump": one keyword of two is not enough.
    assert kb.search("sodium pump", root=root).matches == []

    result = kb.search("sodium reactor", root=root)
    assert [m.path for m in result.matches] == ["knowledge_base/heat_exchangers/sodium_ihx"]
    assert result.message == (
        "There is 1 related model in the knowledge base: "
        "knowledge_base/heat_exchangers/sodium_ihx (Sodium IHX)."
    )


def test_a_keyword_outside_the_summary_needs_min_hits(tmp_path):
    root = tmp_path / "knowledge_base"
    _model(root, "parts/few", "# Few\n\nA part.\n", {"notes.txt": "baffle\n" * (kb.MIN_HITS - 1)})
    _model(root, "parts/enough", "# Enough\n\nA part.\n", {"notes.txt": "baffles\n" * kb.MIN_HITS})

    result = kb.search("baffle", root=root)

    assert [m.path for m in result.matches] == ["knowledge_base/parts/enough"]
    assert result.matches[0].matched_terms == {"baffle": kb.MIN_HITS}


def test_at_most_three_models_best_first(tmp_path):
    root = tmp_path / "knowledge_base"
    for i in range(5):
        _model(root, f"heat_exchangers/ihx_{i}", f"# IHX {i}\n\nAn IHX.\n", {"x.py": "ihx\n" * i})

    result = kb.search("IHX", root=root)

    assert result.entries_searched == 5
    assert [m.path for m in result.matches] == [
        f"knowledge_base/heat_exchangers/ihx_{i}" for i in (4, 3, 2)
    ]


def test_generated_files_and_reference_copies_are_skipped(tmp_path):
    root = tmp_path / "knowledge_base"
    many = "kidney\n" * (kb.MIN_HITS + 2)
    _model(root, "x/model", "# Model\n\nNothing here.\n", {
        "output/build.log.txt": many,
        ".venv/lib/site.py": many,
        "ref/report.txt": many,
        "model.egg-info/PKG-INFO.txt": many,
        "ihx_solid.step": many,
        "notes.txt": "kidney\n",
    })

    assert kb.search("kidney", root=root).matches == []


def test_title_summary_and_context(root):
    match = kb.search(EXAMPLE, root=root).matches[0]

    assert match.title == "Sodium IHX"
    assert match.summary == "Intermediate heat exchanger (IHX) of a sodium-cooled fast reactor."
    assert match.matched_terms == {"ihx": 2, "heat": 1, "exchanger": 1}
    # Lines with the most keywords first.
    assert match.context == [
        "README.md:3: Intermediate heat exchanger (IHX) of a sodium-cooled fast reactor.",
        "README.md:1: # Sodium IHX",
    ]


def test_summary_is_plain_text(tmp_path):
    root = tmp_path / "knowledge_base"
    _model(root, "a/b", "# **Bold** title\n\n```\ncode block\n```\n\nSee **this** [link](x.md) "
           "and `code`.\nSecond line.\n\nNext paragraph.\n")

    assert kb._title_and_summary(root / "a" / "b") == (
        "Bold title", "See this link and code. Second line."
    )


def test_errors(tmp_path):
    with pytest.raises(kb.KnowledgeBaseError, match="no keywords"):
        kb.search("find similar models in the knowledge base", root=tmp_path)
    with pytest.raises(kb.KnowledgeBaseError, match="missing"):
        kb.search("IHX", root=tmp_path / "nowhere")


# ---------------------------------------------------------------------------
# The real knowledge base
# ---------------------------------------------------------------------------


def test_real_knowledge_base_finds_the_abtr_ihx():
    best = kb.search(EXAMPLE).matches[0]

    assert best.path == "knowledge_base/heat_exchangers/ABTR_IHX"
    assert "ABTR" in best.title
    assert best.score == 1.0
    assert best.context[0].startswith("README.md:1: # IHX")


def test_real_knowledge_base_has_no_bicycles():
    assert kb.search("bicycle frame").matches == []


def test_every_real_model_is_found_by_its_title():
    """Guards new entries: a README title must make its model findable."""
    entries = kb.find_entries()
    assert entries
    for entry in entries:
        title, _summary = kb._title_and_summary(entry)
        path = f"knowledge_base/{entry.relative_to(kb.KNOWLEDGE_BASE_DIR).as_posix()}"
        assert path in [m.path for m in kb.search(title).matches], title

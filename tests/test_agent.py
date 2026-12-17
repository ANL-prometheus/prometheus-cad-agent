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

"""Tests for the Prometheus CAD Agent skills.

No platform needed: the DeepLynx upload is mocked (it checks each file while it
still exists), and the event queue is a mock. The first test builds the server,
which catches a broken agent_card.json. Run with `uv run pytest`.
"""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import build123d as bd
import pytest

import agent as agent_module
from agent import (
    DRAW_SKILL,
    KB_SKILL,
    PIN_CELL_SKILL,
    RENDER_SKILL,
    SHAPE_SKILL,
    PrometheusCADAgent,
)

AGENT_DIR = Path(__file__).resolve().parents[1]


def _make_agent() -> PrometheusCADAgent:
    return PrometheusCADAgent(
        agent_name="Prometheus CAD Agent", agent_card_path=str(AGENT_DIR / "agent_card.json")
    )


@pytest.fixture
def uploads(monkeypatch):
    """Mock send_deeplynx_artifact on every agent; record each upload, and read the
    STEP file back before the temporary folder disappears."""
    records = []

    async def upload(self, **kwargs):
        path = kwargs["file_path"]
        record = {"name": kwargs["name"], "mime_type": kwargs["mime_type"], "size": path.stat().st_size}
        if path.suffix == ".step":
            shape = bd.import_step(path)
            record["labels"] = [c.label for c in shape.children] if shape.children else []
            record["volume"] = shape.volume
        if path.suffix == ".png":
            from PIL import Image

            record["png_size"] = Image.open(path).size
        records.append(record)
        return SimpleNamespace(artifact_id=f"art-{len(records)}", uri="deeplynx://test")

    monkeypatch.setattr(PrometheusCADAgent, "send_deeplynx_artifact", upload)
    monkeypatch.setattr(agent_module, "ConnectionConfig", SimpleNamespace(from_env=lambda: None))
    return records


def _form(event_queue) -> str:
    """The INPUT_REQUIRED form payload, as JSON text (field names, hint)."""
    from google.protobuf.json_format import MessageToDict

    event = event_queue.enqueue_event.await_args_list[-1].args[0]
    return json.dumps(MessageToDict(event.status.message.parts[0].data))


def test_build_app_loads_agent_card():
    agent = _make_agent()

    assert agent.build_app(register_on_startup=False) is not None
    assert {s.id for s in agent.agent_card.skills} == {
        SHAPE_SKILL, PIN_CELL_SKILL, RENDER_SKILL, DRAW_SKILL, KB_SKILL,
    }


@pytest.mark.parametrize("skill_id", [None, "cad_plot_table"])
async def test_unknown_or_missing_skill(context, event_queue, skill_id):
    result = await _make_agent()._execute({"skill_id": skill_id}, context, event_queue)

    assert result["status"] == "error"
    assert "Unknown skill" in result["error"]


# ---------------------------------------------------------------------------
# cad_create_pin_cell
# ---------------------------------------------------------------------------


async def test_pin_cell_openmc_defaults(context, event_queue, uploads):
    result = await _make_agent()._execute({"skill_id": PIN_CELL_SKILL}, context, event_queue)

    assert result["status"] == "success", result
    assert result["step_artifact_id"] == "art-1"
    assert "stl_artifact_id" not in result
    assert result["units"] == "cm"
    assert result["defaults_from"] == "OpenMC examples/pincell"
    assert result["parameters"]["pitch"] == 1.25984
    assert result["parts"]["fuel"] == pytest.approx(math_pi_r2h(0.39218, 2.0), rel=1e-5)
    (step,) = uploads  # the STEP file only
    assert step["mime_type"] == "model/step" and step["name"] == "pwr_pin_cell.step"
    assert step["labels"] == ["fuel", "gap", "clad", "water"]
    assert step["volume"] == pytest.approx(1.25984**2 * 2.0 * 1000, rel=1e-5)  # mm^3
    # Status lines were streamed (building, uploading).
    assert event_queue.enqueue_event.await_count >= 2


async def test_pin_cell_custom_values_without_water(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {"skill_id": PIN_CELL_SKILL, "height": 100, "include_moderator": False,
         "name": "tall pin"},
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert set(result["parts"]) == {"fuel", "gap", "clad"}
    assert "defaults for fuel_radius" in result["defaults_from"]
    assert [u["name"] for u in uploads] == ["tall_pin.step"]


async def test_pin_cell_rejects_impossible_geometry(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {"skill_id": PIN_CELL_SKILL, "pitch": 0.5}, context, event_queue
    )

    assert result["status"] == "error"
    assert "half the pitch" in result["error"]
    assert uploads == []


# ---------------------------------------------------------------------------
# cad_create_shape
# ---------------------------------------------------------------------------


async def test_shape_cylinder_in_mm(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {"skill_id": SHAPE_SKILL, "shape": "cylinder", "radius": 10, "height": 50, "units": "mm"},
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert result["units"] == "mm"
    assert result["volume"] == pytest.approx(math_pi_r2h(10, 50), rel=1e-5)
    assert uploads[0]["name"] == "cylinder.step"
    assert uploads[0]["volume"] == pytest.approx(math_pi_r2h(10, 50), rel=1e-5)


async def test_shape_asks_for_missing_dimensions_then_resumes(context, event_queue, uploads):
    agent = _make_agent()
    params = {"skill_id": SHAPE_SKILL, "shape": "tube", "height": 3}

    first = await agent._execute(dict(params), context, event_queue)
    assert first == {}
    form = _form(event_queue)
    assert "outer_radius" in form and "inner_radius" in form and "height" not in form.split("hint")[0]
    assert uploads == []

    second = await agent._execute({**params, "outer_radius": 2, "inner_radius": 1}, context, event_queue)
    assert second["status"] == "success", second
    assert second["dimensions"] == {"outer_radius": 2, "inner_radius": 1, "height": 3}


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"shape": "pyramid"}, "shape must be one of"),
        ({"shape": "box", "length": 1, "width": 1, "height": 1, "units": "furlong"}, "Unknown unit"),
        ({"shape": "tube", "outer_radius": 1, "inner_radius": 2, "height": 1}, "inner_radius"),
    ],
)
async def test_shape_errors(context, event_queue, uploads, params, message):
    result = await _make_agent()._execute({"skill_id": SHAPE_SKILL, **params}, context, event_queue)

    assert result["status"] == "error"
    assert message in result["error"]
    assert uploads == []


def math_pi_r2h(r, h):
    return math.pi * r * r * h


# ---------------------------------------------------------------------------
# cad_render_views
# ---------------------------------------------------------------------------


@pytest.fixture
def pin_step(tmp_path):
    import cad_geometry as geo

    spec, _ = geo.PinCellSpec.from_params({}, "cm")
    return geo.export_step(geo.make_pin_cell(spec), tmp_path, "pwr_pin_cell", "cm")


def _artifacts(agent, monkeypatch, files):
    """Make get_artifact_file_path resolve ids to local files."""

    async def fake(artifact_id, **kwargs):
        if artifact_id not in files:
            raise FileNotFoundError(artifact_id)
        return files[artifact_id]

    monkeypatch.setattr(agent, "get_artifact_file_path", fake)


async def test_render_pin_cell_views(context, event_queue, uploads, monkeypatch, pin_step):
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"step-1": pin_step})

    result = await agent._execute(
        {"skill_id": RENDER_SKILL, "step_artifact_id": "step-1", "width": 1200}, context, event_queue
    )

    assert result["status"] == "success", result
    assert result["render_artifact_id"] == "art-1"
    assert result["views"] == ["front", "top", "isometric"]
    assert result["parts"] == ["fuel", "gap", "clad", "water"]
    assert result["sectioned"] is True
    (png,) = uploads
    assert png["mime_type"] == "image/png"
    assert png["name"] == "pwr_pin_cell_views.png"
    assert png["png_size"][0] == 1200


async def test_render_without_section(context, event_queue, uploads, monkeypatch, pin_step):
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"step-1": pin_step})

    result = await agent._execute(
        {"skill_id": RENDER_SKILL, "step_artifact_id": "step-1", "section": False, "width": 600},
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert result["sectioned"] is False


async def test_render_create_then_render_chain(context, event_queue, uploads, monkeypatch, tmp_path):
    """What the orchestrator does for "make a tube and show it": the STEP of the
    first skill is the input of the second."""
    agent = _make_agent()
    kept = {}
    original = PrometheusCADAgent.send_deeplynx_artifact

    async def keep_step(self, **kwargs):
        ref = await original(self, **kwargs)
        if kwargs["file_path"].suffix == ".step":
            copy = tmp_path / kwargs["file_path"].name
            copy.write_bytes(kwargs["file_path"].read_bytes())
            kept[ref.artifact_id] = copy
        return ref

    monkeypatch.setattr(PrometheusCADAgent, "send_deeplynx_artifact", keep_step)
    created = await agent._execute(
        {"skill_id": SHAPE_SKILL, "shape": "tube", "outer_radius": 2, "inner_radius": 1, "height": 5},
        context, event_queue,
    )
    _artifacts(agent, monkeypatch, kept)

    rendered = await agent._execute(
        {"skill_id": RENDER_SKILL, "step_artifact_id": created["step_artifact_id"], "width": 600},
        context, event_queue,
    )

    assert rendered["status"] == "success", rendered
    assert rendered["parts"] == ["tube"]
    assert rendered["sectioned"] is False


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "step_artifact_id is required"),
        ({"step_artifact_id": "missing"}, "not in this conversation"),
        ({"step_artifact_id": "notes"}, "not a STEP file"),
        ({"step_artifact_id": "mesh"}, "STEP files only"),
        ({"step_artifact_id": "notes", "width": "big"}, "width"),
    ],
)
async def test_render_errors(context, event_queue, uploads, monkeypatch, tmp_path, params, message):
    notes = tmp_path / "notes.txt"
    notes.write_text("not a model")
    mesh = tmp_path / "ball.stl"
    mesh.write_text("solid part\n  facet normal 0 0 1\n    outer loop\n      vertex 0 0 0\n      vertex 1 0 0\n      vertex 0 1 0\n    endloop\n  endfacet\nendsolid part\n")
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"notes": notes, "mesh": mesh})

    result = await agent._execute({"skill_id": RENDER_SKILL, **params}, context, event_queue)

    assert result["status"] == "error"
    assert message in result["error"]
    assert uploads == []


# ---------------------------------------------------------------------------
# cad_draw_views
# ---------------------------------------------------------------------------


async def test_draw_pin_cell(context, event_queue, uploads, monkeypatch, pin_step):
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"step-1": pin_step})

    result = await agent._execute(
        {"skill_id": DRAW_SKILL, "step_artifact_id": "step-1", "width": 1200}, context, event_queue
    )

    assert result["status"] == "success", result
    assert result["drawing_artifact_id"] == "art-1"
    assert result["views"] == ["front", "top", "isometric"]
    assert result["hidden_lines"] is True
    assert result["visible_edges"]["front"] == 4
    (png,) = uploads
    assert png["mime_type"] == "image/png"
    assert png["name"] == "pwr_pin_cell_drawing.png"
    assert png["png_size"][0] == 1200


async def test_draw_without_hidden_lines(context, event_queue, uploads, monkeypatch, pin_step):
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"step-1": pin_step})

    result = await agent._execute(
        {"skill_id": DRAW_SKILL, "step_artifact_id": "step-1", "hidden_lines": "false", "width": 600},
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert result["hidden_lines"] is False


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "step_artifact_id is required"),
        ({"step_artifact_id": "missing"}, "not in this conversation"),
        ({"step_artifact_id": "mesh"}, "STEP files only"),
        ({"step_artifact_id": "notes"}, "not a STEP file"),
        ({"step_artifact_id": "notes", "width": "big"}, "width"),
    ],
)
async def test_draw_errors(context, event_queue, uploads, monkeypatch, tmp_path, params, message):
    notes = tmp_path / "notes.txt"
    notes.write_text("not a model")
    mesh = tmp_path / "ball.stl"
    mesh.write_text("solid part\n  facet normal 0 0 1\n    outer loop\n      vertex 0 0 0\n      vertex 1 0 0\n      vertex 0 1 0\n    endloop\n  endfacet\nendsolid part\n")
    agent = _make_agent()
    _artifacts(agent, monkeypatch, {"notes": notes, "mesh": mesh})

    result = await agent._execute({"skill_id": DRAW_SKILL, **params}, context, event_queue)

    assert result["status"] == "error"
    assert message in result["error"]
    assert uploads == []


# ---------------------------------------------------------------------------
# cad_search_knowledge_base
# ---------------------------------------------------------------------------


async def test_search_knowledge_base_finds_the_ihx(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {
            "skill_id": KB_SKILL,
            "query": "I'm building a model of an IHX heat exchanger and want to see if there "
            "are similar models in the knowledge base",
        },
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert result["query_terms"] == ["ihx", "heat", "exchanger"]
    assert 1 <= len(result["matches"]) <= 3
    best = result["matches"][0]
    assert best["path"] == "knowledge_base/heat_exchangers/ABTR_IHX"
    assert best["path"] in result["message"]
    assert set(best) == {"path", "title", "summary", "matched_terms", "score", "context"}
    assert uploads == []  # a search publishes no files


async def test_search_knowledge_base_reads_a_plain_text_request(context, event_queue, uploads):
    """A request whose text is not JSON reaches the skill as params["message"]."""
    result = await _make_agent()._execute(
        {"skill_id": KB_SKILL, "message": "intermediate heat exchanger"}, context, event_queue
    )

    assert result["status"] == "success", result
    assert result["matches"][0]["path"] == "knowledge_base/heat_exchangers/ABTR_IHX"


async def test_search_knowledge_base_no_related_models(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {"skill_id": KB_SKILL, "query": "a bicycle frame"}, context, event_queue
    )

    assert result["status"] == "success", result
    assert result["message"] == "There are no related models in the knowledge base."
    assert result["matches"] == []


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "query is required"),
        ({"query": "   "}, "query is required"),
        ({"query": "find similar models in the knowledge base"}, "no keywords"),
    ],
)
async def test_search_knowledge_base_errors(context, event_queue, uploads, params, message):
    result = await _make_agent()._execute({"skill_id": KB_SKILL, **params}, context, event_queue)

    assert result["status"] == "error"
    assert message in result["error"]

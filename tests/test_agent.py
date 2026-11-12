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
from agent import PIN_CELL_SKILL, SHAPE_SKILL, PrometheusCADAgent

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
    assert {s.id for s in agent.agent_card.skills} == {SHAPE_SKILL, PIN_CELL_SKILL}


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
    assert result["stl_artifact_id"] == "art-2"
    assert result["units"] == "cm"
    assert result["defaults_from"] == "OpenMC examples/pincell"
    assert result["parameters"]["pitch"] == 1.25984
    assert result["parts"]["fuel"] == pytest.approx(math_pi_r2h(0.39218, 2.0), rel=1e-5)
    step, stl = uploads
    assert step["mime_type"] == "model/step" and step["name"] == "pwr_pin_cell.step"
    assert step["labels"] == ["fuel", "gap", "clad", "water"]
    assert step["volume"] == pytest.approx(1.25984**2 * 2.0 * 1000, rel=1e-5)  # mm^3
    assert stl["mime_type"] == "model/stl" and stl["size"] > 1000
    # Status lines were streamed (building, uploading).
    assert event_queue.enqueue_event.await_count >= 2


async def test_pin_cell_custom_values_without_water(context, event_queue, uploads):
    result = await _make_agent()._execute(
        {"skill_id": PIN_CELL_SKILL, "height": 100, "include_moderator": False,
         "export_stl": False, "name": "tall pin"},
        context, event_queue,
    )

    assert result["status"] == "success", result
    assert result["stl_artifact_id"] is None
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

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

"""
Prometheus CAD Agent.

Builds simple parametric geometry with build123d and publishes it as STEP files
(plus an STL preview that the chat's 3D viewer renders).

Skills (see agent_card.json):

- ``cad_create_shape``: one solid (box, cylinder, tube, sphere, cone, torus,
  hexagonal prism). Missing dimensions are asked for with a form.
- ``cad_create_pin_cell``: a PWR pin cell (fuel, gap, clad, water) as a STEP
  assembly of named solids. Defaults are OpenMC's pincell example.

The geometry itself lives in ``cad_geometry.py``; this file is the plumbing.
"""

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any

from prometheus_api.agent import EventQueue, MissingInput, PrometheusAgent, RequestContext
from prometheus_api.storage_client import ConnectionConfig

import cad_geometry as geo

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

SHAPE_SKILL = "cad_create_shape"
PIN_CELL_SKILL = "cad_create_pin_cell"
STEP_MIME = "model/step"
STL_MIME = "model/stl"


def _error(message: str, **extra: Any) -> dict[str, Any]:
    # The client-agent checks the "error" key, so it must always be non-empty.
    return {"status": "error", "error": message, **extra}


def _want_stl(params: dict[str, Any]) -> bool:
    value = params.get("export_stl")
    return True if value is None else geo._as_bool(value)


class PrometheusCADAgent(PrometheusAgent):
    """Prometheus CAD Agent."""

    async def _execute(
        self,
        params: dict[str, Any],
        context: RequestContext,
        event_queue: EventQueue,
    ) -> dict[str, Any]:
        """Route the call to the skill the orchestrator picked.

        The base class puts the card's skill id into ``params["skill_id"]``. Answers
        to an input-required form come back merged into ``params`` on a second call.
        """
        handler = {
            SHAPE_SKILL: self._create_shape,
            PIN_CELL_SKILL: self._create_pin_cell,
        }.get(params.get("skill_id"))
        if handler is None:
            return _error(f"Unknown skill: {params.get('skill_id')}")
        return await handler(params, context, event_queue)

    async def _status(self, context: RequestContext, event_queue: EventQueue, message: str) -> None:
        await self.send_status_update(context=context, event_queue=event_queue, message=message)

    # ------------------------------------------------------------------
    # cad_create_shape
    # ------------------------------------------------------------------

    async def _create_shape(
        self, params: dict[str, Any], context: RequestContext, event_queue: EventQueue
    ) -> dict[str, Any]:
        shape = str(params.get("shape") or "").strip().lower()
        if shape not in geo.SHAPE_DIMENSIONS:
            return _error(f"shape must be one of: {', '.join(geo.SHAPES)}.")
        try:
            unit = geo.check_unit(params.get("units"))
        except geo.GeometryError as exc:
            return _error(str(exc))

        # Ask for the dimensions this shape still needs, as number fields.
        missing = geo.missing_dimensions(shape, params)
        if missing:
            await self.send_input_required(
                context,
                event_queue,
                missing_inputs=[
                    MissingInput(
                        name=name,
                        description=f"{geo.SHAPE_DIMENSIONS[shape][name]}, in {unit}.",
                        user_prompt=f"{geo.SHAPE_DIMENSIONS[shape][name]} ({unit})?",
                        type="number",
                    )
                    for name in missing
                ],
                hint=f"A {shape.replace('_', ' ')} needs {', '.join(missing)} (in {unit}).",
            )
            return {}

        dims = {name: params[name] for name in geo.SHAPE_DIMENSIONS[shape]}
        stem = geo.safe_stem(str(params.get("name") or ""), fallback=shape)
        await self._status(context, event_queue, f"Building the {shape.replace('_', ' ')}…")
        return await self._build_and_publish(
            context,
            event_queue,
            build=lambda: geo.make_shape(shape, dims),
            stem=stem,
            unit=unit,
            stl=_want_stl(params),
            description=f"{shape.replace('_', ' ')} ({', '.join(f'{k}={v}' for k, v in dims.items())} {unit})",
            extra={"shape": shape, "dimensions": dims},
        )

    # ------------------------------------------------------------------
    # cad_create_pin_cell
    # ------------------------------------------------------------------

    async def _create_pin_cell(
        self, params: dict[str, Any], context: RequestContext, event_queue: EventQueue
    ) -> dict[str, Any]:
        try:
            unit = geo.check_unit(params.get("units"))
            spec, defaulted = geo.PinCellSpec.from_params(params, unit)
        except geo.GeometryError as exc:
            return _error(str(exc))

        stem = geo.safe_stem(str(params.get("name") or ""), fallback="pwr_pin_cell")
        await self._status(context, event_queue, "Building the pin cell (fuel, gap, clad, water)…")
        source = (
            "OpenMC examples/pincell"
            if len(defaulted) == len(geo.OPENMC_PINCELL_CM)
            else ("user values; OpenMC pincell defaults for " + ", ".join(defaulted) if defaulted else "user values")
        )
        return await self._build_and_publish(
            context,
            event_queue,
            build=lambda: geo.make_pin_cell(spec),
            stem=stem,
            unit=unit,
            stl=_want_stl(params),
            # The water box would hide the pin: the preview removes a quarter.
            preview=geo.cutaway,
            description=f"PWR pin cell, pitch {spec.pitch} {unit}, height {spec.height} {unit}",
            extra={
                "parameters": spec.as_dict(),
                "defaults_from": source,
                "materials": {
                    name: material for name, (material, _color) in geo.PIN_REGIONS.items()
                },
            },
        )

    # ------------------------------------------------------------------
    # Shared: build in a thread, export, upload
    # ------------------------------------------------------------------

    async def _build_and_publish(
        self,
        context: RequestContext,
        event_queue: EventQueue,
        *,
        build,
        stem: str,
        unit: str,
        stl: bool,
        description: str,
        extra: dict[str, Any],
        preview=None,
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)

            def work():
                shape = build()
                preview_shape = preview(shape) if (stl and preview) else None
                files = geo.export_files(shape, out_dir, stem, unit, stl=stl, stl_shape=preview_shape)
                return geo.summarize(shape), files

            try:
                # OpenCascade blocks: run it in a thread so the agent keeps answering.
                summary, files = await asyncio.to_thread(work)
            except geo.GeometryError as exc:
                return _error(str(exc))

            await self._status(context, event_queue, "Uploading the STEP file…")
            storage = ConnectionConfig.from_env()
            metadata = {"units": unit, **{k: v for k, v in summary.items() if k != "bounding_box"}}
            step_ref = await self.send_deeplynx_artifact(
                context=context,
                event_queue=event_queue,
                file_path=files.step,
                name=files.step.name,
                description=description,
                storage_config=storage,
                mime_type=STEP_MIME,
                tags=["cad", "step"],
                metadata=metadata,
            )
            stl_id = None
            if files.stl is not None:
                stl_ref = await self.send_deeplynx_artifact(
                    context=context,
                    event_queue=event_queue,
                    file_path=files.stl,
                    name=files.stl.name,
                    description=f"Preview mesh of {files.step.name}"
                    + (" (cutaway)" if preview else ""),
                    storage_config=storage,
                    mime_type=STL_MIME,
                    tags=["cad", "stl", "preview"],
                    metadata={"units": unit, "step_artifact_id": step_ref.artifact_id},
                )
                stl_id = stl_ref.artifact_id

        message = f"Created {files.step.name} (volume {summary['volume']} {unit}^3)."
        if stl_id:
            message += " The STL preview renders in the chat."
        return {
            "status": "success",
            "message": message,
            "step_artifact_id": step_ref.artifact_id,
            "stl_artifact_id": stl_id,
            "units": unit,
            **summary,
            **extra,
        }


if __name__ == "__main__":
    agent = PrometheusCADAgent(agent_name="Prometheus CAD Agent")
    agent.run()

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

Builds simple parametric geometry with build123d and publishes it as STEP files,
and shows STEP models as PNG images (3D renders or 2D line drawings).

Skills (see agent_card.json):

- ``cad_create_shape``: one solid (box, cylinder, tube, sphere, cone, torus,
  hexagonal prism). Missing dimensions are asked for with a form.
- ``cad_create_pin_cell``: a PWR pin cell (fuel, gap, clad, water) as a STEP
  assembly of named solids. Defaults are OpenMC's pincell example.
- ``cad_render_views``: one PNG with front, top, and isometric views of a STEP
  artifact, rendered offscreen with PyVista; assemblies are sectioned.
- ``cad_draw_views``: the same three views as a 2D line drawing (hidden edges
  dashed): an SVG from OpenCascade's hidden-line removal, converted with CairoSVG.
- ``cad_search_knowledge_base``: a keyword search of ``knowledge_base/`` for
  reference models related to a modeling task (at most three, best first).

The geometry lives in ``cad_geometry.py``, the renderer in ``cad_render.py``, the
line drawings in ``cad_drawing.py``, and the knowledge-base search in
``cad_knowledge.py``; this file is the plumbing.
"""

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any

from prometheus_api.agent import EventQueue, MissingInput, PrometheusAgent, RequestContext
from prometheus_api.storage_client import ConnectionConfig

import cad_drawing
import cad_geometry as geo
import cad_knowledge as kb
import cad_render

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

SHAPE_SKILL = "cad_create_shape"
PIN_CELL_SKILL = "cad_create_pin_cell"
RENDER_SKILL = "cad_render_views"
DRAW_SKILL = "cad_draw_views"
KB_SKILL = "cad_search_knowledge_base"
PNG_MIME = "image/png"
STEP_MIME = "model/step"


def _error(message: str, **extra: Any) -> dict[str, Any]:
    # The client-agent checks the "error" key, so it must always be non-empty.
    return {"status": "error", "error": message, **extra}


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
            RENDER_SKILL: self._render_views,
            DRAW_SKILL: self._draw_views,
            KB_SKILL: self._search_knowledge_base,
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
    # cad_render_views
    # ------------------------------------------------------------------

    async def _render_views(
        self, params: dict[str, Any], context: RequestContext, event_queue: EventQueue
    ) -> dict[str, Any]:
        artifact_id = params.get("step_artifact_id")
        if not artifact_id:
            return _error(
                "step_artifact_id is required: a STEP file from cad_create_shape or "
                "cad_create_pin_cell, or an uploaded STEP file."
            )
        section = params.get("section")
        section = None if section is None else geo._as_bool(section)
        try:
            width = int(params.get("width") or 1500)
        except (TypeError, ValueError):
            return _error("width must be a whole number of pixels.")

        try:
            path = await self.get_artifact_file_path(
                artifact_id, context=context, artifacts=params.get("artifacts")
            )
        except FileNotFoundError:
            return _error("That artifact is not in this conversation.")

        title = str(params.get("title") or "").strip()
        await self._status(context, event_queue, "Rendering the front, top, and isometric views…")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / f"{geo.safe_stem(path.stem, fallback='model')}_views.png"

            def work():
                parts = cad_render.load_parts(path)
                return cad_render.render_views(parts, png, sectioned=section, title=title, width=width)

            try:
                # VTK and OpenCascade block: render in a thread.
                result = await asyncio.to_thread(work)
            except cad_render.RenderError as exc:
                return _error(str(exc))

            await self._status(context, event_queue, "Uploading the views…")
            ref = await self.send_deeplynx_artifact(
                context=context,
                event_queue=event_queue,
                file_path=png,
                name=png.name,
                description="Front, top, and isometric views"
                + (" (sectioned)" if result.sectioned else "")
                + f" of {path.name}",
                storage_config=ConnectionConfig.from_env(),
                mime_type=PNG_MIME,
                tags=["cad", "render", "png"],
                metadata={"source_artifact_id": str(artifact_id), "parts": result.parts},
            )

        return {
            "status": "success",
            "message": (
                f"Rendered front, top, and isometric views of {path.name}"
                + (" with section cuts" if result.sectioned else "")
                + "."
            ),
            "render_artifact_id": ref.artifact_id,
            "views": ["front", "top", "isometric"],
            "parts": result.parts,
            "sectioned": result.sectioned,
        }

    # ------------------------------------------------------------------
    # cad_draw_views
    # ------------------------------------------------------------------

    async def _draw_views(
        self, params: dict[str, Any], context: RequestContext, event_queue: EventQueue
    ) -> dict[str, Any]:
        artifact_id = params.get("step_artifact_id")
        if not artifact_id:
            return _error(
                "step_artifact_id is required: a STEP file from cad_create_shape or "
                "cad_create_pin_cell, or an uploaded STEP file."
            )
        hidden = params.get("hidden_lines")
        hidden = True if hidden is None else geo._as_bool(hidden)
        try:
            width = int(params.get("width") or 1500)
        except (TypeError, ValueError):
            return _error("width must be a whole number of pixels.")

        try:
            path = await self.get_artifact_file_path(
                artifact_id, context=context, artifacts=params.get("artifacts")
            )
        except FileNotFoundError:
            return _error("That artifact is not in this conversation.")

        title = str(params.get("title") or "").strip()
        await self._status(context, event_queue, "Drawing the front, top, and isometric views…")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / f"{geo.safe_stem(path.stem, fallback='model')}_drawing.png"

            def work():
                shape = cad_drawing.load_shape(path)
                return cad_drawing.draw_views(shape, png, hidden_lines=hidden, title=title, width=width)

            try:
                # Hidden-line removal blocks: run it in a thread.
                result = await asyncio.to_thread(work)
            except (cad_drawing.DrawingError, cad_render.RenderError) as exc:
                return _error(str(exc))

            await self._status(context, event_queue, "Uploading the drawing…")
            ref = await self.send_deeplynx_artifact(
                context=context,
                event_queue=event_queue,
                file_path=png,
                name=png.name,
                description=f"Line drawing (front, top, isometric) of {path.name}",
                storage_config=ConnectionConfig.from_env(),
                mime_type=PNG_MIME,
                tags=["cad", "drawing", "png"],
                metadata={"source_artifact_id": str(artifact_id), "hidden_lines": hidden},
            )

        return {
            "status": "success",
            "message": f"Drew front, top, and isometric line views of {path.name}"
            + (", hidden edges dashed." if hidden else "."),
            "drawing_artifact_id": ref.artifact_id,
            "views": ["front", "top", "isometric"],
            "hidden_lines": hidden,
            "visible_edges": result.visible_edges,
            "hidden_edges": result.hidden_edges,
        }

    # ------------------------------------------------------------------
    # cad_search_knowledge_base
    # ------------------------------------------------------------------

    async def _search_knowledge_base(
        self, params: dict[str, Any], context: RequestContext, event_queue: EventQueue
    ) -> dict[str, Any]:
        # A request whose text is not JSON arrives as params["message"].
        query = str(params.get("query") or params.get("message") or "").strip()
        if not query:
            return _error(
                "query is required: describe the modeling task, e.g. "
                "'a model of an intermediate heat exchanger (IHX)'."
            )
        await self._status(context, event_queue, "Searching the knowledge base…")
        try:
            # It reads every file of the knowledge base: search in a thread.
            result = await asyncio.to_thread(kb.search, query)
        except kb.KnowledgeBaseError as exc:
            return _error(str(exc))
        return {
            "status": "success",
            "message": result.message,
            "query_terms": result.query_terms,
            "entries_searched": result.entries_searched,
            "matches": [match.as_dict() for match in result.matches],
        }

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
        description: str,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)

            def work():
                shape = build()
                return geo.summarize(shape), geo.export_step(shape, out_dir, stem, unit)

            try:
                # OpenCascade blocks: run it in a thread so the agent keeps answering.
                summary, step_path = await asyncio.to_thread(work)
            except geo.GeometryError as exc:
                return _error(str(exc))

            await self._status(context, event_queue, "Uploading the STEP file…")
            metadata = {"units": unit, **{k: v for k, v in summary.items() if k != "bounding_box"}}
            step_ref = await self.send_deeplynx_artifact(
                context=context,
                event_queue=event_queue,
                file_path=step_path,
                name=step_path.name,
                description=description,
                storage_config=ConnectionConfig.from_env(),
                mime_type=STEP_MIME,
                tags=["cad", "step"],
                metadata=metadata,
            )

        message = (
            f"Created {step_path.name} (volume {summary['volume']} {unit}^3). To see it, pass "
            "step_artifact_id to cad_render_views (3D) or cad_draw_views (line drawing)."
        )
        return {
            "status": "success",
            "message": message,
            "step_artifact_id": step_ref.artifact_id,
            "units": unit,
            **summary,
            **extra,
        }


if __name__ == "__main__":
    agent = PrometheusCADAgent(agent_name="Prometheus CAD Agent")
    agent.run()

# Prometheus CAD Agent

Parametric CAD agent for the Prometheus platform. It builds simple geometry with
[build123d](https://github.com/gumyr/build123d) (on OpenCascade) and publishes **STEP** files
(the chat shows them as downloads). It works with STEP only: no STL meshes. To see a model, it
renders STEP files as a **PNG** with front, top, and isometric views: shaded 3D renders
([PyVista](https://pyvista.org), offscreen) or 2D line drawings (hidden-line removal, SVG
converted with [CairoSVG](https://cairosvg.org)). It also searches a knowledge base of reference
parametric CAD models ([`knowledge_base/`](knowledge_base/)) for models related to a modeling task.

## Skills

| Skill id | Does | Inputs | Returns |
|---|---|---|---|
| `cad_create_shape` | One solid, centered on the origin, axis along z: `box`, `cylinder`, `tube`, `sphere`, `cone`, `torus`, `hex_prism`. Missing dimensions are asked for with a form. | `shape` (required), the dimensions of that shape, `units`, `name` | `step_artifact_id`, `volume`, `bounding_box`, `dimensions` |
| `cad_create_pin_cell` | A PWR pin cell as a STEP assembly of named solids `fuel`, `gap`, `clad`, `water`. | all optional: `fuel_radius`, `clad_inner_radius`, `clad_outer_radius`, `pitch`, `height`, `include_moderator`, `units`, `name` | `step_artifact_id`, `parts` (volume per region), `parameters`, `defaults_from`, `materials` |
| `cad_render_views` | One PNG with three labeled views side by side: front, top, isometric. Assemblies are sectioned (half section in front, quarter cutaway in isometric) with a legend of the part names. | `step_artifact_id` (required; a STEP from the skills above, or an uploaded STEP), `section`, `title`, `width` | `render_artifact_id`, `views`, `parts`, `sectioned` |
| `cad_draw_views` | The same three views as a 2D line drawing at one common scale: visible edges solid, hidden edges dashed. | `step_artifact_id` (required), `hidden_lines`, `title`, `width` | `drawing_artifact_id`, `views`, `hidden_lines`, `visible_edges`, `hidden_edges` |
| `cad_search_knowledge_base` | Keyword search of `knowledge_base/` for reference models related to a modeling task: at most three, best match first, or "There are no related models in the knowledge base." | `query` (required): the modeling task in plain words | `matches` (each: `path`, `title`, `summary`, `matched_terms`, `score`, `context` lines), `query_terms`, `entries_searched` |

**Pin cell defaults** come from OpenMC's
[`examples/pincell/build_xml.py`](https://github.com/openmc-dev/openmc/blob/develop/examples/pincell/build_xml.py):
fuel OR 0.39218 cm, clad IR 0.40005 cm, clad OR 0.45720 cm, pitch 1.25984 cm. OpenMC's cell is
infinite in z with reflective sides; the CAD cell is 2 cm tall (z = -1..1, the example's source
box). The four regions tile the square exactly (shared faces, no overlaps), which suits CAD-based
transport such as DAGMC. The material names of the example are returned with the result; STEP
itself carries only the part names.

**Units.** Default `cm`; `mm`, `m`, `in` also work. The STEP file is always physically correct:
OpenCascade stores it in mm and scales from the unit you chose. The skills make no LLM calls; the orchestrator turns the request into numbers.

**Views.** Front looks along +y, top looks down -z (both with parallel projection, as in a
drawing), isometric looks from (+1, +1, +1). Sections are cut on the exact B-rep before
tessellation, so cut faces are clean; they are on by default for assemblies and off for single
solids. Parts named `fuel`, `gap`, `clad`, `water`
keep their pin cell colors; other parts get a palette color.

**Line drawings.** OpenCascade's hidden-line removal (build123d `drawing_view`) projects
the whole model at once for each view, so a part behind another one is drawn hidden; all three
views use parallel projection and one common scale. Each view's 2D edges are moved to their own
panel in one coordinate system and written with a single build123d `ExportSVG` (layers `visible`,
dashed `hidden`, and `text`, the labels being build123d `Text` shapes), so the views share one
scale. CairoSVG converts the SVG to PNG on white; it needs the system Cairo library: the image
installs `libcairo2`, which also brings fontconfig and the DejaVu fonts used for the labels.

**Headless rendering.** VTK picks X11, then EGL, then OSMesa at runtime. The image installs
`libosmesa6` (a software renderer: no display, no GPU) and sets
`VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow`. To run the tests on a host without a display,
install OSMesa and Cairo too (`apt-get install libosmesa6 libcairo2` on Debian/Ubuntu).

**Knowledge base search.** A plain keyword search (`cad_knowledge.py`), no LLM. Each folder
`knowledge_base/<component type>/<model>/` is one model. The query's keywords are matched after
common words and generic ones ("model", "build", "CAD", "similar") are dropped and plurals are
folded. A keyword counts for a model when it is in the folder names or the README's title or first
paragraph, or appears at least 3 times in the model's text files. A model is related when more than
half of the keywords count for it. Up to three related models come back, best first, each with the
lines that match best.

Try in a fresh chat: *"Create a PWR pin cell like the OpenMC example and show it to me"* (the
orchestrator chains `cad_create_pin_cell` and `cad_render_views`), or *"Make a tube 10 cm long"*
(the skill asks for the radii), then *"Make a line drawing of it"*, or *"I'm building a model of
an IHX heat exchanger; are there similar models in the knowledge base?"*.

## Files

| File | Purpose |
|------|---------|
| `agent.py` | The agent: a `PrometheusAgent` subclass; `_execute` dispatches on `skill_id`, asks for missing inputs, builds and renders in a worker thread, and uploads the STEP/PNG files to DeepLynx. |
| `cad_geometry.py` | Pure build123d code, no platform calls: the shapes, the pin cell, the summary, and the STEP export. Copied into the image by its own `COPY` line. |
| `cad_drawing.py` | Pure drawing code, no platform calls: hidden-line projection of the three views, the SVG sheet, and the CairoSVG conversion. Copied into the image by its own `COPY` line. |
| `cad_render.py` | Pure rendering code, no platform calls: loads a STEP (named parts), cuts the sections, and draws the three-view PNG with PyVista offscreen. Copied into the image by its own `COPY` line. |
| `cad_knowledge.py` | Pure search code, no platform calls: the keyword search of `knowledge_base/`. Copied into the image by its own `COPY` line. |
| `agent_card.json` | Declares the agent's name, description, and skills. The orchestrator reads this to decide when to route to you. |
| `prompts/` | Prompt template files loaded by your agent code when prompts get too large for `agent.py`. |
| `workflows/` | Optional agent-owned workflow definitions inserted into the served agent card. |
| `knowledge_base/` | Reference parametric CAD models (source only), grouped by component type, searched by `cad_search_knowledge_base`; see `knowledge_base/README.md`. Copied into the image by its own `COPY` line. |
| `pyproject.toml` | Extra Python dependencies your code imports directly. |
| `uv.lock` | Created by your first `uv sync`. Commit it with `pyproject.toml`; the image build fails without it. |
| `Dockerfile` | Builds the image from the pinned `prometheus_api` base image. |
| `.dockerignore` | Keeps `.venv`, `tests/`, and `__pycache__` out of the build context, so they can't invalidate the image's `COPY` layers, and keeps files built or downloaded inside `knowledge_base/` (STEP output, venvs, reference PDFs) out of the image. |
| `docker-compose.yml` | Common service definition for containerized runs. |
| `docker-compose.net_internal.yml` | Default network include for joining the platform Docker network. |
| `docker-compose.net_external.yml` | Network include for exposing the agent port outside Docker. |
| `Makefile` | Convenience wrapper around `docker compose` (`make up`, `make up-fg`, `make down`, `make logs`). |
| `.env.example` | Template for `.env` — copy and fill in real values. |

`prometheus_api`, `a2a`, `starlette`, and `uvicorn` are already installed in the
base image — do **not** add them to `pyproject.toml`.

## Run locally (fast iteration)

```bash
cp .env.example .env          # then fill in real values

uv sync                       # creates .venv with your deps + dev tools (pytest, ruff)
source .venv/bin/activate

# Install prometheus_api pinned to the platform's base image hash
# (PROMETHEUS_API_BASE_IMAGE_HASH in your .env) so local dev matches the
# container. Re-run this when the platform bumps the hash.
uv pip install "git+https://github.com/idaholab/prometheus_core.git@$(grep -E '^PROMETHEUS_API_BASE_IMAGE_HASH=' .env | cut -d= -f2)#subdirectory=sdk"

AGENT_SECRET_REQUIRED=false python agent.py
```

If the target agent is running in Docker, start it in external network mode so
`localhost:8000` reaches the container; see the
[template README run instructions](https://github.com/idaholab/prometheus_core/blob/devel/agent-template/README.md#run-it).

The agent starts on `http://localhost:8000`. Test it:

```bash
curl -s -X POST http://localhost:8000 \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $AGENT_SECRET" \
  -d '{
    "jsonrpc": "2.0",
    "method": "message/send",
    "id": "1",
    "params": {
      "message": {
        "messageId": "msg-1",
        "role": "user",
        "parts": [{"kind": "text", "text": "{\"input_data\": \"hello\"}"}],
        "metadata": {"skillId": "cad_create_pin_cell"}
      }
    }
  }' | python -m json.tool
```

(`skillId` lives in `message.metadata` — that is where the base class reads it.)

Without Redis, per-conversation state and the artifact registry fall back to an
in-memory dict — fine for local development.

## Run the tests

```bash
uv run pytest                 # tests/ — extend as you implement _execute
uv run ruff check .           # lint
```

## Run with Docker

Optionally set `PROMETHEUS_API_BASE_IMAGE_HASH` in `.env` (find the current value in
`platform/Makefile`), or let it default to `latest`. To build against the SDK in your
checkout, set `LOCAL_SDK=true` instead to build FROM the `prometheus_api:local` image the platform
builds (`make base-image` in `platform/`). Then:

```bash
make up-fg       # build + start in the foreground (Ctrl-C to stop)
make up          # build + start detached
make logs        # tail logs (add SERVICE=<name> for one service)
make down        # stop and remove
```

These wrap `docker compose` and layer in the network-mode override.

By default, `make` includes `docker-compose.net_internal.yml`, so the agent joins
the platform's Docker network. Start the platform first, then run `make up` or
`make up-fg` here. Without a running platform, Docker cannot attach to that network.

To expose the agent port outside Docker instead, set both external mode variables:

```bash
EXTERNAL_AGENT_HOST=my-host.example.gov EXTERNAL_AGENT_PORT=8042 make up
```

`prometheus.host.internal` is the hostname for "the host machine from inside a
container." `docker-compose.yml` maps it to Docker's host gateway on every OS,
so the agent container can call host-published platform services.

If exactly one of `EXTERNAL_AGENT_HOST` or `EXTERNAL_AGENT_PORT` is set, `make`
stops before running Compose.

For in-tree platform deployment, copy this directory into
`platform/agents/<name>/` and run `make generate && make up` from the
`platform/` directory.

## Customizing

1. **`agent_card.json`** — set `name`, `description` (a one-sentence capability
   statement the orchestrator reads), and the skill's `inputSchema`,
   `output_format`, and `usage_notes`.
2. **`agent.py`** — read your inputs from `params`, do the work, return a plain
   `dict`. Use `self.send_status_update(...)` for progress messages.
3. **`prompts/`** — move large static LLM prompts into text files and load them
   with `load_prompt(...)` from `prometheus_api`.
4. **`workflows/`** — add workflow YAML/JSON files when this agent should publish
   workflow templates to the platform. Rename `example_workflow.yaml.example` to
   `.yaml` only after reviewing it; `.yaml` files are auto-published.
5. **Custom HTTP endpoints** — use `self.add_http_endpoint(...)` for small JSON
   endpoints or `self.add_static_endpoint(...)` for authenticated static assets
   such as viewer plugin files. Registered endpoints are advertised in the raw
   agent card under `endpoints`.
6. **`pyproject.toml`** — add any packages your code imports with `uv add <pkg>`,
   which also updates `uv.lock`.

See **TUTORIAL.md** in the template repository for a full walkthrough, including
emitting artifacts, asking the user for missing inputs (`INPUT_REQUIRED`),
multiple skills, agent-owned workflows, custom endpoints, prompt files, and
DeepLynx file storage.

## Key environment variables

| Variable | Purpose |
|----------|---------|
| `AGENT_PORT` | Port the agent listens on (default `8000`). |
| `EXTERNAL_AGENT_HOST` / `EXTERNAL_AGENT_PORT` | Optional Docker external mode. Leave both unset to join the platform Docker network; set both to expose the agent port and register `http://{host}:{port}`. |
| `AGENT_SECRET` | Shared bearer token for A2A auth. Must match the platform's. |
| `AGENT_SECRET_REQUIRED` | Set `false` to disable auth — local development only. |
| `AGENT_WORKFLOWS` | Optional workflow directory override. Defaults to `workflows` next to `agent_card.json`. |
| `REGISTRY_URL` | Platform backend URL where the agent registers on startup (`http://backend:8000` in Docker). |
| `REDIS_URL` / `REDIS_PASSWORD` | Conversation state and artifact registry. |
| `PROMETHEUS_API_BASE_IMAGE_HASH` | Base image tag the Dockerfile builds from. |
| `LOCAL_SDK` | `true` builds FROM the locally built `prometheus_api:local` instead of the registry. |
| `JWKS_URL` | Multi-user identity (recommended): the platform operator's JWKS URL — point it at the **platform backend** (`https://<platform-host>/.well-known/jwks.json`), not at another agent. Fetches the verification key automatically, including any rotation done through the platform's admin UI. See below. |
| `USER_IDENTITY_PUBLIC_KEY` | Multi-user identity (alternative to `JWKS_URL`): a static public key from the platform operator. **Never** the private key — this agent only verifies. Won't observe a key rotated through the admin UI; re-ask the operator for the new key if verification starts failing. |
| `USER_IDENTITY_ISS` / `USER_IDENTITY_AUD` | Must match the platform operator's values exactly. |
| `DEEPLYNX_KEY` / `DEEPLYNX_SECRET` | Required DeepLynx authentication pair; alternatively use `DEEPLYNX_JWT_TOKEN`. |
| `DEEPLYNX_JWT_TOKEN` | Alternative to key/secret authentication; do not set both methods. |
| `DEEPLYNX_ORG_ID` / `DEEPLYNX_PROJECT_ID` | Required DeepLynx organization and project IDs. |
| `DEEPLYNX_DATA_SOURCE_ID` | Optional when the project has a default data source. |
| `DEEPLYNX_BASE_URL` | Optional; uses the SDK default when omitted. |

See `.env.example` for the full list, including proxy and runtime settings.

### Verifying platform users (multi-user)

If the platform is running in multi-user mode, every request carries a verified
`user_id`:

```python
async def _execute(self, params, context, event_queue):
    user_id = params["user_id"]  # verified by the base class; never spoofable
```

Signing is RS256 only, so this agent never needs (or should have) a private
key — only `JWKS_URL` or `USER_IDENTITY_PUBLIC_KEY`. Prefer `JWKS_URL` pointed
at the platform backend: platforms with an admin UI can generate, activate,
and retire signing keys through Postgres, and only `JWKS_URL` picks that up
automatically (a static `USER_IDENTITY_PUBLIC_KEY` needs manual updating after
every rotation). Generate/inspect keys with `prometheus-identity-keygen`
(ships in `prometheus_api`, already installed in this image) or `openssl`.
See
[TUTORIAL.md](https://github.com/idaholab/prometheus_core/blob/devel/agent-template/TUTORIAL.md#verifying-which-platform-user-is-calling-you-multi-user-identity)
and
[Identity Key Management](https://github.com/idaholab/prometheus_core/blob/devel/sdk/docs/agent/IDENTITY_KEY_MANAGEMENT.md)
for the full picture.

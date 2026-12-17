# Knowledge base

Reference parametric CAD models for the CAD agent. Each entry builds its models from a published
design document and traces every input to its source. Entries are grouped by component type.

The agent does not use this folder yet, and the Docker image does not copy it.

| Entry | Component | Source document | Models (STEP) |
|---|---|---|---|
| [`heat_exchangers/ABTR_IHX`](heat_exchangers/ABTR_IHX/) | Intermediate heat exchanger of the Advanced Burner Test Reactor, a 250 MWt sodium-cooled fast reactor | ANL-ABR-1 (Argonne, 2006) | solid structure; tube-side and shell-side sodium domains |

An entry stores only what is needed to build its models: the parameters, the design calculations,
the geometry code and their documentation. Generated files (STEP, renders) and reference PDFs are
kept out of git; each entry's README says how to build the models and where to find the references.

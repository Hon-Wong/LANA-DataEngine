# LANA-DataEngine

Data pipelines of the LANA project: acquisition, processing into pretraining datasets, synthesis, post-training
data, evaluation sets and training mixtures. One place to find what data exists, how it was made, and why.

**Top-level rule:** every code answer row is executed, checked by verifiable test cases, and passed by two independent teacher votes on its statement and answer before it is used
([POLICIES.md](POLICIES.md)); each pipeline's compliance is in its README and in the index.

**Start here:** [docs/pipelines.md](docs/pipelines.md) lists every registered pipeline, with an overview graph.
Each pipeline directory has a README with a generated diagram of its steps, keep rules and counts.

## Layout

```
README.md               this page
POLICIES.md             hard rules for all data work
docs/
  pipelines.md          generated index + overview graph (do not edit by hand)
  pipeline_spec.md      pipeline directory and pipeline.yaml format
  lifecycle.md          stages and processing levels
  stage_menus.md        standard step sequence per data type
  storage.md            where data lives (cluster roots, purge rules, Hugging Face)
  schemas/              row schemas (lana-doc-v1) and registry formats
  decisions/            YYYYMMDD_<topic>.md: proposal, evidence, outcome; negative results are kept
  <domain>_data.md      per-domain inventory and runbook (owned by the domain line)
registry/
  pipelines.yaml        one row per pipeline, all domains (source of docs/pipelines.md)
pipelines/<domain>/<stage>/<name>/
  pipeline.yaml         steps, counts, edges (diagram source)
  README.md  LOG.md  scripts/  (+ configs/, sbatch/ where used)
tools/
  render_pipelines.py   validates pipeline.yaml + registry, renders diagrams and the index
lana_de/
  verify/               run programs under test and keep per-row evidence (lana-verify-v1)
tests/                  python3 -m unittest discover -s tests
```

Planned next (see `docs/decisions/20261202_top_level_plan.md`): `registry/datasets.yaml`, `components.yaml`,
held-out registry, the shared decontamination index under `eval/decontam/`, and the rest of the `lana_de/` library.

## Taxonomy

- **Domain** (one owning line each): `web`, `code`, `math`, `docs`, `qa`, `agentic`, `security`, `multilingual`,
  `sft`; `all` for cross-domain mixtures, serving and tooling.
- **Stage:** `acquire`, `pretrain`, `synth`, `post`, `eval`, `mix`, `serve`, `publish`, `tools`.
- **Processing level** of each step: L0 acquisition, L1 normalization, L2 rules / dedup / decontamination,
  L3 light model filtering or LLM judging, L4 generative rewrite, L5 generation of new content.
  L4/L5 output is always a separate dataset; raw and filtered data are kept.

## Adding or updating a pipeline

1. Add or edit the row in `registry/pipelines.yaml`.
2. Create `pipelines/<domain>/<stage>/<name>/` with `pipeline.yaml`, `README.md`, `LOG.md`, `scripts/`
   (format: [docs/pipeline_spec.md](docs/pipeline_spec.md)).
3. Run `python3 tools/render_pipelines.py` (needs PyYAML) and commit the regenerated files.
   CI runs `--check` and fails if a diagram or the index is out of date.

Scripts are copied unchanged from where they ran; `scripts/SOURCES.md` records each file's original path and sha256.

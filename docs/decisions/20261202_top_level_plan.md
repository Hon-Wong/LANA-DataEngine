# LANA-DataEngine top-level plan (v0.3, 2026-12-02, Claude 623cf627)

Status: adopted as the starting structure on 2026-12-06 (skeleton pushed); later changes get their own decision files.
History: v0.1 grouped by stage (chat). v0.2 grouped by domain → stage (matches session ownership). v0.3 (this) adds what
the 801-30B report (SII GAIR, `claude_nexn3_20261202/report_801.txt`), the Elliot digest (`elliot_digest.md`) and the
LANA inventory (`lana_pipeline_inventory.md`, 38 pipelines, 14 gaps) taught us:
processing levels on every stage, standard stage menus per data type, model components as versioned and evaluated
objects, mixture "cells", a data-debugging loop, post-training-headroom evaluation, a decisions log that keeps negative
results, and an agentic-trajectory pipeline.

## 1. Taxonomy

**Level 1 — data type / domain (one owning session each):**
`web`, `code`, `math`, `docs` (PDF, books, papers), `qa` (question banks, open QA), `agentic` (executable tasks and
trajectories), `security`, `multilingual`, `sft` (post-training families). Science is a tag across web/docs/qa.

**Level 2 — stage:** `acquire`, `pretrain` (process into pretraining datasets), `synth` (generation / rewriting),
`post` (SFT / RL), `eval`, `mix`, `serve` — unchanged from v0.2.

**Processing level on every step (from Data Darwinism, as used by 801):**
| level | meaning | examples |
|---|---|---|
| L0 | acquisition | crawl, snapshot, ingest |
| L1 | format normalization | HTML→text, OCR, unified schema |
| L2 | rule-based filtering | heuristics, exact/MinHash dedup, decontam |
| L3 | lightweight model filtering / tagging | quality and ad classifiers, LLM judge, subject tags |
| L4 | generative refinement | selective rewrite, OCR repair, symbol refinement |
| L5 | cognitive completion | gap completion, CoT rollout, synthesis, agentic trajectories |
Every step writes a row stamp `{stage, level, component@version, policy, ts}`; L4–L5 output is a separate dataset
variant, never an in-place replacement of the raw/L3 data (keep raw; trust is read from stamps).

## 2. Standard stage menus (pipelines pick from these; deviations documented in their README)
- **web**: L0 extract → L2 heuristics (garbled, SEO spam) → L2 exact + MinHash-LSH dedup → L3 multi-axis tags (topic,
  edu, ad, noise, language) → L4 selective rewrite of ad/noisy docs only → L3 cell review → decontam.
- **code**: L0 frozen snapshot → L1 triage (file / notebook / repo / commit / pr / issue — A7B categories) → L2
  intra-source dedup → L2 **cross-source global dedup** (Stack v3 / SWH / ghhist / HF sets overlap) → L2 **secret and
  config scrub** (801 traced a credential leak to unclean config files) → L3 ad/spam classifier → L3 quality (rules +
  LLM judge) → L1 package (repo-level, templates) → decontam (E0c held-out).
- **math**: L1 unified schema → L3 triage (clean / gap / unsolved) → L4 refine equations and symbols → L5 gap
  completion (two solvers + judge) → L4 multi-view rewrite → L3 audit (conservation checks) → decontam.
- **docs**: L1 OCR → L4 repair + page-quality filter → L2 strip references (papers) → L2 fuzzy dedup → L3 tags → L4
  knowledge rewrite (papers) → L2 length filter.
- **qa**: L1 normalize → L2 clean + exact dedup → L3 context-complete judge → L3 subject/language tags → L5 CoT rollout
  (multiple samples) → L3 verify and bucket by pass rate (difficulty) → L2 solution dedup → decontam.
- **agentic** (new): L0 PRs → L5 executable task = environment + instruction + tests, admitted only if the eval fails
  on the base commit and passes on the reference (fail-before/pass-after gate) → L5 multi-harness rollout → L3
  verification → L3 anti-hack scan (fetching the fix, upstream remotes, cached site-packages, deselecting tests, ...)
  → trajectories for the long-context stage. Owner and compute: The project lead's decision.

## 3. Repository layout
```
LANA-DataEngine/
  README.md                 navigation, taxonomy, rules in one screen
  POLICIES.md               hard rules (section 6)
  docs/
    lifecycle.md            stage contracts + processing levels
    stage_menus.md          section 2, with each step's contract
    schemas/                lana-raw-v1, lana-doc-v1, lana-sft-v1, lana-rl-v1, lana-traj-v1, lana-eval-v1
    storage.md              locations, scratch 40-day purge, what lives on WORK / HF
    decisions/              YYYYMMDD_<topic>.md: proposal, evidence, outcome, **negative results kept**
    <domain>_data.md        per-domain inventory + runbook (owned by the domain line)
  registry/                 machine-readable source of truth (owners edit their rows; tools/ validates)
    pipelines.yaml          id, domain, stage, owner, code dir, docs, status
    datasets.yaml           id, version, path, schema, rows/tokens, license, hf_repo, status, produced_by, inputs
    components.yaml         classifiers / rewriters / judges / verifiers / OCR: task, eval set, versions, scores
    cells/                  per-dataset tag histograms (dataset × tag × language) = mixture atoms
    mixtures/               recipes referencing datasets or cells, with weights, token budgets and stage
    heldout/                all held-out / benchmark lists (math holdout, code E0c, security, tiny-SFT, ...)
    sources/                source lists incl. GitHub repo registry (code line)
    publications.yaml       HF repos (org/name, gated, from which dataset version, card trust statement)
  pipelines/<domain>/<stage>/<name>/   README.md, LOG.md (Symptom / Root cause / Fix / Lesson), scripts/, sbatch/, configs/
  components/<name>/        task definition, eval-set pointer, prompts v1..vN, distillation, per-version results
  eval/
    decontam/               shared index builder (13-gram + normalized exact; CJK-aware normalizer)
    tiny_sft/               headroom probe: fixed light SFT + post-SFT benchmarks (adopt 801's set when released)
    base_protocols/         max-over-protocols base evaluation
    aptitude/               learning-aptitude curves (score vs log SFT budget)
  debug/
    detectors/              output-pattern detectors (repetition, template jump, secrets, ads, self-spawning)
    trace/                  model sample → dataset subset → pipeline stage; training step → document (trace_step.py)
  serve/<model>/            teacher/judge serving recipes (dsv41_dpep, flashnext_fleet, ...); one copy each
  lana_de/                  shared library: schema, layout writer (.complete last), admission validator,
                            stamps/provenance, dedup, decontam, verifiers, detectors, hub upload, slurm helpers
  tools/                    registry → catalog pages, purge report, cell builder, drift check, script index
  reports/                  YYYYMMDD_<topic>.md
  tests/                    schema, validator, verifier/component regression, registry drift
```

## 4. The four loops the engine runs (adapted from 801)
1. **Component loop (experience → metric)**: a human defines the task; a strong model labels an eval set; an agent
   iterates the prompt/model against it; the strong model labels training data; a compact classifier is distilled;
   every version's score is recorded in `components.yaml`; deployment requires no regression (801 caught v2 drops).
2. **Data-debugging loop**: sample the latest checkpoints (greetings, common questions, bare markers) → detectors
   extract degenerate patterns → scan every registered subset for the signature → attribute to a pipeline stage via
   stamps → fix proposed, owner approves → re-evaluate → same-day LOG entry. Runs on every main-run evaluation.
3. **Headroom loop**: mixture and recipe decisions are judged by Tiny-SFT, max-over-protocols base eval and learning
   aptitude, not by base scores alone (801: base flat while post-SFT +1.5–2.4; rank correlation 0.44–0.80).
4. **Acquisition loops**: site discovery measured by verified yield per round; crawl coverage = pages fetched / SEO
   page estimate; both logged per source.
All four write into `docs/decisions/`, `LOG.md` and the registry, so the next proposal starts from what failed.

## 5. Cluster data layout and naming (unchanged from v0.2)
`lana_data/{raw/<domain>/<source>/<date>, std/<dataset_id>/<version>, tok/<tokenizer>/..., gen/<pipeline>/<run_id>,
mix/<mixture_id>}`; standardized dirs hold `train/*.parquet` (zstd, ~32 MB row groups by bytes), `dataset_info.json`,
`validation.json`, `checksums/rows.sha256`, `post_validation.json` (admission gate), `.complete` (written last).
Dataset id `<domain>.<stage>.<source>[_<variant>]`, version `vYYYYMMDD`; L4/L5 variants carry `_rw<model>` /
`_syn<pipeline>`. Script names `<verb>_<object>.py`. Existing data is registered in place, not moved.

## 6. POLICIES.md
The project lead's rules: precision over recall; keep raw data; GPL included, NC allowed (academic); download everything, held-out
exclusion only noted; 13-gram decontam against all benchmarks; code counted only after global near-dup dedup; no eval
harness inside training docs; mid-training chat data uses the chat template with response-only loss; never write
compute-node /tmp; every record carries a self-describing source_ref; do not evade the scratch purge, track it.
Engine rules added in v0.3: every step declares its processing level and stamps rows; L4/L5 output never replaces its
input; every model component has an eval set and a no-regression gate; nothing enters a mixture without
`post_validation.json`; mixture decisions cite headroom evidence and keep negative results; registries are generated or
validated by tools and CI fails on drift.

## 7. Ownership
Domain lines keep their owners (code: f92a5d38; security: security session; sft / math: to be confirmed). The
coordinator (Claude 623cf627) owns POLICIES, schemas, registry format and tools, lana_de/, eval/ (decontam, tiny-SFT,
protocols), debug/, components.yaml format, catalog and purge reports, and onboarding. Orphan lines from the inventory
(4B SFT DataEngine, external math intake, STEM expansion, math8k db_*, B1024 prompt pools, SWE environments, RL pools)
get an owner or `status: frozen` in the first registry pass.

## 8. First steps (in order)
P0 (now): push skeleton (README, POLICIES, docs/lifecycle + stage_menus + schemas v0, registry formats); seed
`pipelines.yaml` / `datasets.yaml` from the 38-pipeline inventory; purge report for in-training scratch groups (six r6
groups reach their 40-day mark 12-11…12-13); regenerate the data catalog (last built 11-02).
P1: lana_de core (schema, layout writer, admission validator, stamps); unified held-out registry + decontam index;
code line rebases onto main.
P2: components registry with the first loop (code quality / ad-spam classifier); detectors run on LANA-Coder
checkpoint samples; Tiny-SFT protocol wired to checkpoint evaluation.
P3: agentic pipeline proposal (tasks from the code line's PR crawl, DSV41 DP+EP as rollout model, harness set,
anti-hack scan) for the project lead's decision.

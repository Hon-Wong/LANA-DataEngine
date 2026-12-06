# Lifecycle: stages, processing levels and loops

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

## Loops the engine runs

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

# Standard stage menus

Pipelines pick their steps from these sequences; deviations are documented in the pipeline README.
Levels are defined in [lifecycle.md](lifecycle.md).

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

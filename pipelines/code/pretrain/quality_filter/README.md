# code/pretrain/quality_filter

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain (L2 rules, L3 classifier / LLM judge)  
**Status:** planned

Ad / spam classifier and rules + LLM-judge quality filter for every code category, after cross-source dedup and secret
scrubbing (order follows the SII 801 code pipeline: frozen snapshot -> triage file / notebook / repo / PR ->
intra-source dedup -> cross-source dedup -> ad/spam classifier -> rules + LLM judge -> package).

Components are built with the classifier development loop: a human defines the task, the strongest available model
labels an evaluation set, an agent tunes the prompt against it, the tuned model labels training data, a small model is
distilled and gated on the same evaluation set (regressions block deployment). Discussion threads also drop bots and
templates here.

Planned components (registry/components.yaml v0): `code.quality_filter.ad_spam` (classifier, L3), `code.quality_filter.quality_judge` (judge, L3), `code.quality_filter.thread_bot` (detector, L2); eval sets under `components/<id>/eval/`; gate precision >= deployed version and >= 0.95.

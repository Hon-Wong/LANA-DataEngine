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

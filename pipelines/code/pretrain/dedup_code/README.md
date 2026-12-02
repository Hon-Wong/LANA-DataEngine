# code/pretrain/dedup_code

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** planned (M4, target 2026-12-15)

Intra-source dedup first, then one cross-source dedup across all code sources (Stack v3, SWH-derived, ghhist, snapshots, HF sets) (Han 2026-11-18: code is counted only after it): exact keys (`xd_common.key_bytes`) -> MinHash 5-gram, Jaccard >= 0.7 (as Stack v3), one document per cluster. History data: commit SHA dedup first, then near-dup on diffs. Reuses the snapshot pipeline's `sig/`, `xd/`, `kept_keys/` where they exist and the shared `lana_de` MinHash code once it lands.

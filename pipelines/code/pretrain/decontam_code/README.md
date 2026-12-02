# code/pretrain/decontam_code

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** planned (M4)

E0c held-out exclusion (`CM/heldout_code_20261115/exclude/`: whole repos in `reserved_repos.txt`, exact keys in `heldout_keys.npz`, MinHash bands in `heldout_bands.npy`) and 13-gram decontamination against all benchmarks using the shared index from `eval/`. Downloads never filter; this step does.

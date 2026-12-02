# code/pretrain/classify_webcode

**Owner:** code-data session f92a5d38 (Claude)  
**Stage:** pretrain  
**Status:** v2 trained on ~3k + expanded labels; precision must be measured on a gold set before quoting yields.

## Purpose

Classifier that decides whether a Common Crawl page is a code page (web_code).

## Inputs

Extracted pages from acquire/common_crawl_code; Flash-Next labels.

## Outputs

`/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127/models/v2/` (fastText + gradient-boosting), `pred_<crawl>.parquet`.

## How to run

`label*.sbatch` (Flash-Next labelling), `train_v2.sbatch`, `apply_v2.sbatch`.

## Scripts

- `scripts/apply_v2.py`
- `scripts/apply_v2.sbatch`
- `scripts/label.sbatch`
- `scripts/label2.sbatch`
- `scripts/label2_prep.py`
- `scripts/label_analyze.py`
- `scripts/label_client.py`
- `scripts/label_prep.py`
- `scripts/orchestrate_round2.sh`
- `scripts/pilot.sbatch`
- `scripts/train_v2.py`
- `scripts/train_v2.sbatch`
- `scripts/webcode_pilot.py`
- `scripts/yield_from_labels.py`

The copies here mirror the cluster code; the running copies live in the `code/` dir of each root.

# LOG: code.publish.hf_lanacode

## 2026-12-06 LANA-Code-2 refused at ~6.6 TB
- Symptom: raw s100-2 / s100-a stayed at 3 pre-uploaded files for hours.
- Root cause: `403 Forbidden: You have exceeded your public storage space`; `upload_large_folder` retries a 403 forever.
- Fix: the driver kills a round on storage refusal; s100-2 moved to LANA-Code; the two empty repositories deleted.
- Lesson: free organisations hold ~6.6–6.9 TB public; check the round log for 403 text, not only process exit.

## 2026-12-06 workflow markers published
- Symptom: `.uploading/job` and `READY` appeared in six repositories.
- Root cause: lock and marker files lived inside the upload folder.
- Fix: removed with one commit per repository; `hf_publish.py` passes `ignore_patterns` for markers.
- Lesson: keep workflow state outside the folder that is uploaded, or ignore it explicitly.

## 2026-12-06 HOME quota full
- Symptom: raw upload stuck at 0 pre-uploaded files; HOME at 50/50 GB.
- Root cause: hf_xet keeps upload staging and shard cache under `~/.cache/huggingface/xet` (54 GB).
- Fix: `HF_XET_CACHE` on scratch; HOME cache removed after checking no other HF upload was running.
- Lesson: set `HF_XET_CACHE` before any TB upload.

## 2026-12-06 login-node CPU limit
- Symptom: 8 GB shards and TB tables made little or no progress per round.
- Root cause: login nodes kill a process after 600 CPU seconds; Xet re-chunks in-flight files each round.
- Fix: uploads moved to lrd_all_serial jobs (`raw_uploader.sbatch`, 4 CPU / 15 GB, lock per repository).
- Lesson: anything over ~100 GB uploads from serial nodes.

## 2026-12-06 leak check false positives
- Symptom: exports refused buckets for "internal paths".
- Root cause: GitHub repository names and user text legitimately contain `leonardo_work...` / Leonardo paths.
- Fix: the check covers only fields our pipeline writes.
- Lesson: never scan user content for our own path patterns.

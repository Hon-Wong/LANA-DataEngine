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

## 2026-12-08 LANA-Code-3 and LANA-Code-4
- Eight more raw parts (>= 100 stars) published from 00:14Z to 10:15Z: 3/4/5/6 on LANA-Code-3, 7/a/b/c on LANA-Code-4
  (239,124 repositories, 13.26 TB). Checked from the public side: shard counts match the cards, gated=manual, anonymous
  download refused, all 13 parts link to each other.
- Organisation per part moved from hard-coded names into `raw_orgs.tsv`; a storage refusal no longer stops the other
  organisations.
- Packing ran on login nodes at 30-120 shards/h; login02 was four times slower than login01, so one part was moved.
  One serial uploader needs 60-95 min per 1.65 TB part including hashing.
- Lesson: start detached jobs over ssh as a plain `setsid nohup cmd > /dev/null 2>&1 < /dev/null &` line; with `cd x && cmd &`
  a subshell keeps the ssh channel open and the next command never runs.

## 2026-12-09 LANA-Code-5 and LANA-Code-6
- Ten more raw parts from 06:42Z to 16:08Z: s100-d/e/f + s10-00 on LANA-Code-5, s10-04..18 on LANA-Code-6
  (344,607 repositories, 11.96 TB). Online now: 23 parts, 733,142 repositories, 33.4 TB, all checked from the public side.
- s10 parts use two hex digits (4 crawl-log prefixes each, ~1 TB); `pack_raw.py`, `card_raw.py` accept both forms. The
  uploader's one-time finish step (card links, serial slot) is keyed by the checksum of `raw_orgs.tsv`.
- Symptom: a login05 packer stopped at the index step with no traceback. Root cause: the login-node 600 CPU-second
  limit; THP=always made the step spend 107 s in the kernel (2.3 s with PR_SET_THP_DISABLE). Fix: `pack_raw.py` disables
  THP for itself. Lesson: any Python step on a login node that allocates more than a few hundred MB disables THP first.

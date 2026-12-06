# Incident log: code.synth.exec_reasoning

Newest first.

## 2026-11-28 / 29: CodeI/O decontamination missed DS-1000

- **Symptom.** After `code_sft_codeio` was built (job 65452007), a review found that its decontamination had used only
  the 13 benchmarks of the 11-14 set; DS-1000 had been added for `notebook_ds` earlier the same day.
- **Root cause.** `lc_build_cio.py` reuses the 11-14 `lc_common` benchmark list unchanged. DS-1000 was added only inside
  `nb_build.py` and `doc_ingest.py`, by patching that list at run time, so other builders did not inherit it.
- **Fix.** Read-only audit with the DS-1000-aware benchmark set (`ds_audit_codeio.py`, 65458522): 663 hit rows, all
  DS-1000, none for the other 13 benchmarks. `ds_drop_codeio.py` (65459417) wrote filtered copies to `ingest/codeio_ds/`
  (127 files rewritten, 1 hard-linked; originals untouched). The E0c receipts of the unfiltered groups (65458524) moved
  to `receipts_superseded/` (the guard refuses to overwrite a differing receipt); E0c re-run on the filtered manifests
  (65459816): 0 dropped.
- **Lesson.** A benchmark added for one builder must go into the shared decontamination list, and every receipt should
  record the benchmark list it used. Check that list before admitting a group.

## 2026-11-28: E0c guard had no receipts for the new groups

- **Symptom.** The E0c guard (rule 4) requires an exclusion receipt for every group not in the A1 manifest; none existed
  for the v2 exec groups.
- **Root cause.** No tool existed to write a receipt for a group outside the A1 manifest. Exec groups also need more
  than row-level matching: a near-identical L3 exercise can appear under another uuid.
- **Fix.** New `claude_e0c_exclude.py`: repository, exact key, MinHash band and held-out-id tests, plus for exec groups
  the closure over function hashes built from held-out rows (918 hashes). Smoke test 65426177 (10 of 100k rows of one
  trace file dropped by id), full run 65426448: out 973, in 435, trace 501, synth 0 rows dropped; no repository, key or
  band hits. Training uses the filtered manifests.
- **Lesson.** Run exclusion when a group is frozen, not when a mixture is assembled, and include derived-content
  closures for transformed data.

## 2026-11-28: one v2 unit lost to RecursionError

- **Symptom.** Build 65415135 finished 1,822 of 1,823 units; the stats show `unit_error: 1`.
- **Root cause.** A deeply nested snippet in L3 part 00102, row group 5 exceeded Python's recursion limit in an
  `ast` transformer inside the driver. The exception escaped per-row handling and failed the whole unit.
- **Fix.** None; the unit was dropped and the pack ran on 1,822 units.
- **Lesson.** Catch exceptions per row in the driver (or cap AST depth) so one pathological row cannot remove a whole
  row group.

## 2026-11-16: official-layout familiarity in the A1 evaluation

- **Symptom.** The CRUX-O improvement of microanneal arm A1 could not be attributed to code reasoning alone.
- **Root cause.** A1's four exec groups (v1) use the official CRUXEval layout verbatim, including the official
  instruction and, in 5 % of documents, the official examples. The official benchmark prompt therefore also measures
  format familiarity.
- **Fix.** Rewritten-prompt profiles `crux_rw_o_direct` / `crux_rw_o_cot` (plain Python with `# %%` cells, own answer
  extraction) were built and reviewed; most of the gain held up under them, a smaller part was layout familiarity.
- **Lesson.** Score data that copies a benchmark's prompt layout with a rewritten prompt as well. Format-only gains do
  not count.

## 2026-11-15: v1 verify sample had one failing assertion

- **Symptom.** The ledger entry for job 64500841 says "all asserts pass", but `_receipts/verify_sample.json` records
  `assert_FAIL: 1` for `code_exec_out` (7,768 of 7,769 cases; the failing case was
  `assert f('No lemon, no melon') == ['on, n', 'n,']`).
- **Root cause.** Not recorded.
- **Fix.** None; v1 stayed frozen and was used only in the A1 validation run. The v2 verify passed 27,472 / 27,472.
- **Lesson.** Read the verify receipt itself before writing a summary line.

## 2026-11-14: v1 full build blocked by the serial-partition CPU cap

- **Symptom.** `claude_lx_build` on `lrd_all_serial` stayed pending with `QOSMaxCpuPerUserLimit`.
- **Root cause.** That partition allows 8 CPUs per user, all held by the GitHub fetch chain.
- **Fix.** Serial job 64499371 cancelled. With the project lead's approval the build ran on one `boost_usr_prod` node with 32 CPUs and
  the GPUs unused (`claude_lx_boost.sbatch`, 64500841), finishing build, pack and verify in about 30 minutes.
- **Lesson.** Large CPU builds go to booster nodes (CPU only) when the serial partition is occupied.

## 2026-11-14: pilot outputs depended on set iteration order

- **Symptom.** In the 2,600-row pilot some functions returned values whose order changed between processes.
- **Root cause.** String hashing is randomized per process, so iteration over sets (and anything derived from it)
  depends on `PYTHONHASHSEED`.
- **Fix.** Functions that use sets must give identical outputs under 4 extra hash seeds and identical traces under 3;
  set values are printed sorted. The pilot's independent check then passed 6,662 / 6,662 assertions.
- **Lesson.** Run every execution label under several hash seeds before trusting it.

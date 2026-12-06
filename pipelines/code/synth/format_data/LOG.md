# Incident log: code.synth.format_data

Newest first.

## 2026-11-28: S4 decontamination dropped most single-case problems

- **Symptom.** The first S4 render (job 65404190) dropped 8,243 of 14,562 executed problems as contaminated, almost all of
  them single-case (AtCoder-style) statements.
- **Root cause.** Our statements share layout phrases with LiveCodeBench, e.g. "The input is given from Standard Input in
  the following format". Those phrases form 13-token windows that match the benchmark index without any shared problem
  content.
- **Fix.** `s4_render.py` ignores 13-grams that occur in 30 or more of our own statements (3,453 such grams) and keeps the
  exact statement check. The rerun (job 65404211) dropped 2,469 and kept 12,093 problems (single 5,399, multi 6,694).
- **Lesson.** When generated data deliberately copies an evaluation layout, the n-gram check must separate layout
  boilerplate from content, or it removes the layout the data exists to teach. Inspect what a decontamination gate
  drops before accepting its keep rate.

## 2026-11-27/28: new verifier checkpoints do not load on A100

- **Symptom.** MiMo-V2.6-Flash-MOPD (FP8 attention, MXFP4 experts) and MiniMax-M3.1-Flash (MXFP8, NVFP4 experts) failed
  to load in vLLM 0.30 on the A100 nodes (MiMo FP8 qkv loader shape error on its 8-KV-head sliding-window layers;
  MiniMax NVFP4 expert-scale shape 384 vs 192). After conversion MiMo loaded but answered only with commas.
- **Root cause.** The official checkpoints target Hopper/Blackwell quantization formats. For MiMo the suspected cause is
  vLLM's Triton attention kernel for different K/V head sizes (192 vs 128) with sliding windows and sinks on A100; it was
  not confirmed.
- **Fix.** MiniMax was fully converted to BF16 with vLLM's reference dequantization math (`minimax_bf16.py`, 796 GiB,
  job 65393913) and served TP4 x PP5 on five nodes (`fleet_node_fmt.sh`, LAYOUT=multi); its smoke test answered
  correctly. MiMo was dropped from the verifier set on 2026-11-28 (attention-only and full BF16 copies both produced
  garbage). The verification ran with Qwen3.8-27B, Flash-Next and MiniMax.
- **Lesson.** Check a new model's quantization format before planning around it, prefer BF16 releases, and smoke-test
  the answers, not just server start-up: the attention-only MiMo copy loaded cleanly and still produced garbage. vLLM
  enforces "every weight loaded" only for unquantized checkpoints, so a BF16 conversion can expose weights the quantized
  load silently skipped.

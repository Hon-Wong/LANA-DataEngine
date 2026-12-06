"""Pack verified execution cases into CRUXEval-format plain-text documents (Claude claude_lx_, 2026-11-14).

Reads OUT/units/*.jsonl.gz (from lx_build.py), deduplicates functions globally (alpha-canonical AST hash; the first
occurrence in sorted unit order wins), optionally caps cases per group, then writes per group:
  DEST/<group>/part_XXXXX.parquet  (zstd, 256-row row groups; columns text, source_uid, format, n_steps, n_cases,
                                    source, token_count_est=-1 placeholder not written)
  DEST/_receipts/<group>_sha256.txt, DEST/_receipts/summary.json, DEST/manifest_new_groups.tsv
Document modes (per document, deterministic RNG; 5% / 65% / 30%): 'full' = the exact official CRUXEval prompt prefix (instruction +
official examples) followed by one solved case; 'header' = official instruction sentence + 1-4 solved cases;
'bare' = 1-4 solved cases only. Trace documents hold 1-2 cases.
Usage: lx_pack.py --units-dir OUT/units --dest DEST --prompts prompts.py [--cap-out N --cap-in N --cap-trace N]
       [--tokenizer tokenizer.json --tok-sample 0.02]
"""
import argparse
import collections
import glob
import gzip
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lx_common as C  # noqa: E402

GROUPS = {"out": "code_exec_out", "in": "code_exec_in", "trace": "code_exec_trace"}
SYNTH_GROUP = "code_exec_synth"  # procedurally generated programs (lx_synth.py), all three formats, kept separate
TEMPLATE = {"out": "make_direct_output_prompt", "in": "make_direct_input_prompt", "trace": "make_cot_output_prompt"}
FMT = {"out": "crux_out_direct", "in": "crux_in_direct", "trace": "crux_out_trace"}
ROWS_PER_SHARD = 100_000


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def k_cases(fmt, rng):
    if fmt == "trace":
        return 1 if rng.random() < 0.7 else 2
    r = rng.random()
    return 1 if r < 0.4 else 2 if r < 0.7 else 3 if r < 0.9 else 4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--units-dir", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--prompts", required=True)
    ap.add_argument("--cap-out", type=int, default=0)
    ap.add_argument("--cap-in", type=int, default=0)
    ap.add_argument("--cap-trace", type=int, default=0)
    ap.add_argument("--cap-synth", type=int, default=0, help="cap per format for the synth group")
    ap.add_argument("--tokenizer", default="")
    ap.add_argument("--tok-sample", type=float, default=0.02)
    ap.add_argument("--exclude-units-dir", action="append", default=[])
    ap.add_argument("--group-suffix", default="")
    a = ap.parse_args()
    T = C.load_official_templates(a.prompts)
    dest = Path(a.dest)
    t0 = time.time()
    seen = set()
    stats = collections.Counter()
    global GROUPS, SYNTH_GROUP
    GROUPS = {k: v + a.group_suffix for k, v in GROUPS.items()}
    SYNTH_GROUP = SYNTH_GROUP + a.group_suffix
    prior = set()
    for xd in a.exclude_units_dir:
        for xp in sorted(glob.glob(os.path.join(xd, "*.jsonl.gz"))):
            with gzip.open(xp, "rt") as f:
                for line in f:
                    prior.add(json.loads(line)["func_hash"])
    stats["prior_hashes"] = len(prior)
    print("prior hashes from %s: %d" % (a.exclude_units_dir, len(prior)), flush=True)
    cases = {k: [] for k in GROUPS}
    synth = {k: [] for k in GROUPS}
    files = sorted(glob.glob(os.path.join(a.units_dir, "*.jsonl.gz")))
    for p in files:
        with gzip.open(p, "rt") as f:
            for line in f:
                r = json.loads(line)
                stats["functions_in"] += 1
                stats["functions_in_" + r["source"]] += 1
                if r["func_hash"] in prior:
                    stats["functions_dup_prior"] += 1
                    stats["functions_dup_prior_" + r["source"]] += 1
                    continue
                if r["func_hash"] in seen:
                    stats["functions_dup"] += 1
                    continue
                seen.add(r["func_hash"])
                stats["functions_unique"] += 1
                stats["functions_unique_" + r["source"]] += 1
                rank = collections.Counter()
                for c in r["cases"]:
                    (synth if r["source"] == "synth" else cases)[c["fmt"]].append(
                        (c["text"], r["uid"], r["source"], c["n_steps"], rank[c["fmt"]]))
                    rank[c["fmt"]] += 1
    print("loaded %d unit files, %d functions (%d unique) in %.0fs" % (
        len(files), stats["functions_in"], stats["functions_unique"], time.time() - t0), flush=True)
    caps = {"out": a.cap_out, "in": a.cap_in, "trace": a.cap_trace}
    tok = None
    if a.tokenizer:
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(a.tokenizer)
    summary = {"groups": {}, "stats": None}
    manifest = []
    (dest / "_receipts").mkdir(parents=True, exist_ok=True)
    streams = [(GROUPS[f], f, cases[f], caps[f]) for f in GROUPS] + \
              [(SYNTH_GROUP, f, synth[f], a.cap_synth) for f in GROUPS]
    group_docs = collections.OrderedDict()
    group_meta = collections.defaultdict(lambda: {"cases": 0, "sources_cases": collections.Counter(),
                                                  "n_steps": []})
    for group, fmt, L, cap in streams:
        rng = random.Random("lx_pack:%s:%s" % (group, fmt))
        rng.shuffle(L)
        L.sort(key=lambda c: c[4])  # stable: every function's first case of this format comes before its second
        stats["cases_avail_%s_%s" % (group, fmt)] = len(L)
        if cap and len(L) > cap:
            L = L[:cap]
        rng.shuffle(L)
        stats["cases_used_%s_%s" % (group, fmt)] = len(L)
        tmpl = T[TEMPLATE[fmt]]
        docs = group_docs.setdefault(group, [])
        gm = group_meta[group]
        gm["cases"] += len(L)
        gm["sources_cases"].update(c[2] for c in L)
        if fmt == "trace":
            gm["n_steps"] += [c[3] for c in L]
        i = 0
        while i < len(L):
            r = rng.random()
            mode = "full" if r < 0.05 else "header" if r < 0.70 else "bare"
            k = 1 if mode == "full" else k_cases(fmt, rng)
            chunk = L[i:i + k]
            i += k
            blocks = "\n\n".join(c[0] for c in chunk)
            if mode == "full":
                text = tmpl["prefix"] + blocks
            elif mode == "header":
                text = tmpl["header"] + "\n\n" + blocks
            else:
                text = blocks
            docs.append({"text": text, "source_uid": ";".join(c[1] for c in chunk),
                         "format": FMT[fmt] + "|" + mode, "n_steps": int(sum(c[3] for c in chunk)),
                         "n_cases": len(chunk), "source": ";".join(sorted({c[2] for c in chunk}))})
    for group, docs in group_docs.items():
        if not docs:
            continue
        random.Random("lx_pack_order:" + group).shuffle(docs)  # interleave formats inside the synth group
        gm = group_meta[group]
        gdir = dest / group
        gdir.mkdir(parents=True, exist_ok=True)
        rec = []
        nshard = (len(docs) + ROWS_PER_SHARD - 1) // ROWS_PER_SHARD
        chars = 0
        for s in range(nshard):
            part = docs[s * ROWS_PER_SHARD:(s + 1) * ROWS_PER_SHARD]
            chars += sum(len(d["text"]) for d in part)
            tb = pa.Table.from_pylist(part, schema=pa.schema([
                ("text", pa.string()), ("source_uid", pa.string()), ("format", pa.string()),
                ("n_steps", pa.int32()), ("n_cases", pa.int32()), ("source", pa.string())]))
            outp = gdir / ("part_%05d.parquet" % s)
            tmp = gdir / ("part_%05d.parquet.tmp" % s)
            pq.write_table(tb, tmp, compression="zstd", row_group_size=256)
            os.replace(tmp, outp)
            os.chmod(outp, 0o444)
            rec.append((sha256(outp), str(outp), len(part), outp.stat().st_size))
            manifest.append((group, str(outp)))
        with open(dest / "_receipts" / (group + "_sha256.txt"), "w") as f:
            for h, p, _, _ in rec:
                f.write("%s  %s\n" % (h, p))
        g = {"docs": len(docs), "cases": gm["cases"], "shards": nshard, "chars": chars,
             "bytes_parquet": sum(x[3] for x in rec),
             "formats": dict(collections.Counter(d["format"] for d in docs)),
             "sources_cases": dict(gm["sources_cases"])}
        ns = sorted(gm["n_steps"])
        if ns:
            g["trace_n_steps_quantiles"] = {q: ns[int(q * (len(ns) - 1))] for q in (0.1, 0.25, 0.5, 0.75, 0.9, 0.99)}
        if tok is not None and docs:
            srng = random.Random("tok:" + group)
            samp = [d["text"] for d in docs if srng.random() < a.tok_sample] or [docs[0]["text"]]
            enc = tok.encode_batch(samp, add_special_tokens=False)
            nt = sum(len(e.ids) for e in enc)
            sc = sum(len(t) for t in samp)
            g["tok_sample_docs"] = len(samp)
            g["tokens_per_doc_est"] = nt / len(samp)
            g["chars_per_token_est"] = sc / max(nt, 1)
            g["tokens_est"] = int(round(chars / (sc / max(nt, 1))))
        summary["groups"][group] = g
        print(group, json.dumps(g), flush=True)
    with open(dest / "manifest_new_groups.tsv", "w") as f:
        for grp, p in manifest:
            f.write("%s\t%s\n" % (grp, p))
    summary["stats"] = dict(stats)
    summary["elapsed_s"] = round(time.time() - t0, 1)
    json.dump(summary, open(dest / "_receipts" / "summary.json", "w"), indent=1)
    print(json.dumps(dict(stats), indent=0, sort_keys=True))


if __name__ == "__main__":
    main()

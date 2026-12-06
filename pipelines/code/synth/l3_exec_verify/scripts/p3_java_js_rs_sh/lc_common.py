"""Shared helpers for the LANA-code data build (Claude lanacode-data agent, 2026-11-14).

Normalization (decontamination rule from the brief): lowercase, every run of characters outside [0-9a-z] becomes one
space (strips punctuation and collapses whitespace), split into words.
Word hash = Python str hash (PYTHONHASHSEED must be 0; asserted), n-gram hash = two independent polynomial hashes
over the word hashes (uint64 wrap-around), so a match needs 128 bits to agree.
Benchmark index: every 13-word span of every benchmark prompt / canonical-solution field. A span is *exempt* (not
used for dropping, only counted as 'strict_only') when it is benchmark boilerplate (present in >= 3 distinct items
of one benchmark, same DF_MAX as code_merge/decon_13gram.py) or degenerate (< 4 distinct words, or < 3 words that
contain a letter, or mean word length < 2: number/letter runs such as '0 1 2 ... 12' or 'a b c ... m' produced by
stripping the punctuation of literal arrays).
Exact containment: a document that contains a whole normalized benchmark field is dropped; fields of >= 13 words are
covered by their 13-grams, fields of 8-12 words are matched as whole spans (only informative ones: >= 5 distinct
words, >= 3 words with a letter); fields < 8 words are not used.
"""
import ast
import hashlib
import json
import os
import re
import sys
from itertools import chain
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

assert os.environ.get("PYTHONHASHSEED") == "0" and sys.flags.hash_randomization == 0, "run with PYTHONHASHSEED=0 (no -I/-E)"

CM = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029")
W = Path("/leonardo_work/EUHPC_E07_125/han")
SC = Path("/leonardo_scratch/large/userexternal/hwang004")
QP = SC / "claude_code8b_qwenproto_20261112"
QE = QP / "data/raw/ref_qwencoder/qc/qwencoder-eval/base/benchmarks/multiple-eval/data"
EVALPLUS_REFS = CM / "code_merge/bench/code_bench_refs.jsonl"
MBPP_ORIG = QP / "data/raw/mbpp_orig/mbpp.jsonl"
CRUX = QP / "data/raw/cruxeval_official/data/cruxeval.jsonl"
LCB = W / "codex_code_extension_20261019/lcb/public/livecodebench.jsonl"
BCB = W / "codex_code_extension_20261019/bigcode/private/bigcodebench_v014.parquet"
MPLE_LANGS = ["cpp", "cs", "java", "js", "php", "python", "sh", "ts"]
BENCHES = ["humaneval", "mbpp"] + [f"mple_{l}" for l in MPLE_LANGS] + ["cruxeval", "livecodebench", "bigcodebench"]
BIT = {b: 1 << i for i, b in enumerate(BENCHES)}
N = 13
DF_MAX = 3
M1 = np.uint64(0x9E3779B97F4A7C15)
M2 = np.uint64(0xC2B2AE3D27D4EB4F)
_NRE = re.compile(r"[^0-9a-z]+")
_ALPHA = re.compile(r"[a-z]")


def nwords(text):
    return _NRE.sub(" ", text.lower()).split()


def whash(words):
    return np.fromiter(map(hash, words), dtype=np.int64, count=len(words)).view(np.uint64)


def gram_hash(h, n, mult):
    L = h.size - n + 1
    if L <= 0:
        return np.zeros(0, np.uint64)
    acc = h[0:L].copy()
    for j in range(1, n):
        acc = acc * mult + h[j:j + L]
    return acc


def gram_hash_at(h, starts, n, mult):
    acc = h[starts].copy()
    for j in range(1, n):
        acc = acc * mult + h[starts + j]
    return acc


def jl(p):
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def he_item(x):
    m = re.search(r"(?:HumanEval|Python)[_/](\d+)", str(x))
    return f"he/{int(m.group(1))}" if m else str(x)


# ---------------------------------------------------------------- benchmark references
def bench_rows():
    rows = []

    def add(b, item, field, text, src):
        if isinstance(text, str) and text.strip():
            rows.append(dict(bench=b, item=str(item), field=field, text=text, src=src))

    for r in jl(QE / "humaneval-python.jsonl"):
        it = he_item(r["task_id"])
        add("humaneval", it, "prompt", r["prompt"], "HumanEval (qwencoder-eval multiple-eval copy)")
        add("humaneval", it, "canonical_solution", r["canonical_solution"], "HumanEval")
        add("humaneval", it, "prompt+canonical_solution", r["prompt"] + r["canonical_solution"], "HumanEval")
    for r in jl(EVALPLUS_REFS):
        if r["field"] not in ("prompt", "solution"):
            continue
        if r["bench"] == "humaneval":
            add("humaneval", he_item(r["item"]), "plus_" + r["field"], r["text"], "EvalPlus HumanEval+ (code_merge refs)")
        elif r["bench"] == "mbpp":
            add("mbpp", "mbpp/" + str(r["item"]).split("/")[-1], "plus_" + r["field"], r["text"], "EvalPlus MBPP+ (code_merge refs)")
    for r in jl(MBPP_ORIG):
        tl = r["test_list"]
        if isinstance(tl, str):
            tl = ast.literal_eval(tl)
        it = f"mbpp/{int(r['task_id'])}"
        add("mbpp", it, "prompt_with_tests", r["text"] + "\n" + "\n".join(tl), "MBPP original (974, train/val/test/prompt)")
        add("mbpp", it, "code", r["code"], "MBPP original")
    for L in MPLE_LANGS:
        for r in jl(QP / "inputs" / f"mple_{L}.jsonl"):
            add(f"mple_{L}", he_item(r["task_id"]), "eval_prompt", r["raw_prompt"], "MultiPL-E eval input (qwenproto inputs)")
        if L != "python":
            for r in jl(QE / f"humaneval-{L}.jsonl"):
                add(f"mple_{L}", he_item(r.get("name") or r["task_id"]), "prompt", r["prompt"], "MultiPL-E (qwencoder-eval copy)")
    for r in jl(CRUX):
        add("cruxeval", r["id"], "code", r["code"], "CRUXEval official")
        add("cruxeval", r["id"], "code+assert", f"{r['code']}\nassert f({r['input']}) == {r['output']}", "CRUXEval official")
        add("cruxeval", r["id"], "output", r["output"], "CRUXEval official")
    for r in jl(LCB):
        add("livecodebench", r["source_id"], "question", r["question"], "LiveCodeBench release_v6 (1055)")
        add("livecodebench", r["source_id"], "prompt", r["prompt"], "LiveCodeBench release_v6")
    for r in pq.read_table(BCB).to_pylist():
        it = r["task_id"]
        for f in ("complete_prompt", "instruct_prompt", "canonical_solution"):
            add("bigcodebench", it, f, r[f], "BigCodeBench v0.1.4 (1140)")
        add("bigcodebench", it, "complete_prompt+canonical_solution", r["complete_prompt"] + r["canonical_solution"], "BigCodeBench v0.1.4")
    return rows


class Bench:
    """numpy index of the benchmark 13-grams and short whole fields (built in the parent, inherited by fork)."""

    def __init__(self):
        rows = bench_rows()
        self.rows = rows
        self.fields = []
        H1, H2, BI, IT, FI, DG = [], [], [], [], [], []
        items = {}
        short = {}
        n_short_skipped = 0
        for fi, r in enumerate(rows):
            w = nwords(r["text"])
            self.fields.append(" ".join(w))
            if len(w) >= N:
                h = whash(w)
                a1 = gram_hash(h, N, M1); a2 = gram_hash(h, N, M2)
                H1.append(a1); H2.append(a2)
                BI.append(np.full(a1.size, BENCHES.index(r["bench"]), np.int16))
                IT.append(np.full(a1.size, items.setdefault((r["bench"], r["item"]), len(items)), np.int32))
                FI.append(np.full(a1.size, fi, np.int32))
                isal = [bool(_ALPHA.search(x)) for x in w]
                wl_ = [len(x) for x in w]
                DG.append(np.array([len(set(w[i:i + N])) < 4 or sum(isal[i:i + N]) < 3 or sum(wl_[i:i + N]) < 2 * N
                                    for i in range(a1.size)], bool))
            elif len(w) >= 8:
                if len(set(w)) >= 5 and sum(1 for x in w if _ALPHA.search(x)) >= 3:
                    h = whash(w)
                    short.setdefault(len(w), []).append((int(gram_hash(h, len(w), M1)[0]), int(gram_hash(h, len(w), M2)[0]), BIT[r["bench"]], fi))
                else:
                    n_short_skipped += 1
            else:
                n_short_skipped += 1
        H1 = np.concatenate(H1); H2 = np.concatenate(H2); BI = np.concatenate(BI); IT = np.concatenate(IT)
        FI = np.concatenate(FI); DG = np.concatenate(DG)
        o = np.lexsort((IT, BI, H2, H1))
        H1, H2, BI, IT, FI, DG = H1[o], H2[o], BI[o], IT[o], FI[o], DG[o]
        newpair = np.ones(H1.size, bool); newpair[1:] = (H1[1:] != H1[:-1]) | (H2[1:] != H2[:-1])
        pid = np.cumsum(newpair) - 1
        npair = int(pid[-1]) + 1
        # distinct (pair, bench, item) triples -> items per (pair, bench)
        newtrip = newpair.copy(); newtrip[1:] |= (BI[1:] != BI[:-1]) | (IT[1:] != IT[:-1])
        newpb = newpair.copy(); newpb[1:] |= (BI[1:] != BI[:-1])
        pbid = np.cumsum(newpb) - 1
        items_per_pb = np.bincount(pbid[newtrip], minlength=int(pbid[-1]) + 1)
        pb_pair = pid[newpb]
        boiler = np.zeros(npair, bool)
        np.logical_or.at(boiler, pb_pair, items_per_pb >= DF_MAX)
        mask = np.zeros(npair, np.uint16)
        np.bitwise_or.at(mask, pid, (np.uint16(1) << BI.astype(np.uint16)))
        degen = np.zeros(npair, bool)
        np.logical_or.at(degen, pid, DG)
        h1u = H1[newpair]; h2u = H2[newpair]; fidu = FI[newpair]
        # h1 must be unique for the vectorized probe; drop the (astronomically rare) h1 collisions from the index
        o2 = np.argsort(h1u, kind="stable")
        h1u, h2u, fidu, mask, boiler, degen = h1u[o2], h2u[o2], fidu[o2], mask[o2], boiler[o2], degen[o2]
        dup = np.zeros(h1u.size, bool); dup[1:] = h1u[1:] == h1u[:-1]
        self.h1_collisions = int(dup.sum())
        keep = ~dup
        self.h1, self.h2, self.fid, self.mask = h1u[keep], h2u[keep], fidu[keep], mask[keep]
        self.applied = ~(boiler[keep] | degen[keep])
        self.n_boiler = int(boiler[keep].sum()); self.n_degen = int((degen[keep] & ~boiler[keep]).sum())
        self.short = {}
        for k, lst in short.items():
            a = np.array(lst, dtype=np.uint64)
            o3 = np.argsort(a[:, 0], kind="stable")
            a = a[o3]
            self.short[k] = (a[:, 0].copy(), a[:, 1].copy(), a[:, 2].astype(np.uint16), a[:, 3].astype(np.int64))
        self.n_short_skipped = n_short_skipped
        refs = json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()
        self.refs_sha256 = hashlib.sha256(refs).hexdigest()

    def summary(self):
        import collections
        c = collections.Counter((r["bench"], r["field"]) for r in self.rows)
        items = collections.defaultdict(set)
        for r in self.rows:
            items[r["bench"]].add(r["item"])
        return dict(fields={f"{b}|{f}": n for (b, f), n in sorted(c.items())},
                    items={b: len(v) for b, v in items.items()},
                    grams_total=int(self.h1.size), grams_applied=int(self.applied.sum()),
                    grams_exempt_boilerplate=self.n_boiler, grams_exempt_degenerate=self.n_degen,
                    h1_collisions_dropped=self.h1_collisions,
                    short_fields_used={int(k): int(v[0].size) for k, v in self.short.items()},
                    fields_below_8_words_or_uninformative=self.n_short_skipped,
                    refs_sha256=self.refs_sha256, df_max=DF_MAX, n=N)

    def scan(self, texts):
        """returns (applied bitmask, strict-only bitmask, exact bool) per text"""
        n = len(texts)
        am = np.zeros(n, np.uint16); sm = np.zeros(n, np.uint16); ex = np.zeros(n, bool)
        if n == 0:
            return am, sm, ex
        wl = [nwords(t) if isinstance(t, str) else [] for t in texts]
        lens = np.fromiter((len(w) for w in wl), np.int64, count=n)
        offs = np.zeros(n + 1, np.int64); np.cumsum(lens, out=offs[1:])
        if offs[-1] == 0:
            return am, sm, ex
        h = whash(list(chain.from_iterable(wl)))
        hit_fids = {}
        g = gram_hash(h, N, M1)
        if g.size:
            pos = np.searchsorted(self.h1, g); pos[pos >= self.h1.size] = 0
            m = np.nonzero(self.h1[pos] == g)[0]
            if m.size:
                d = np.searchsorted(offs, m, side="right") - 1
                ok = m + N <= offs[d + 1]
                m, d = m[ok], d[ok]
                if m.size:
                    g2 = gram_hash_at(h, m, N, M2)
                    p = pos[m]
                    ok = self.h2[p] == g2
                    m, d, p = m[ok], d[ok], p[ok]
                    ap = self.applied[p]
                    np.bitwise_or.at(am, d[ap], self.mask[p[ap]])
                    np.bitwise_or.at(sm, d[~ap], self.mask[p[~ap]])
                    for di, fi in zip(d[ap].tolist(), self.fid[p[ap]].tolist()):
                        hit_fids.setdefault(di, set()).add(fi)
        for k, (s1, s2, smask, sfid) in self.short.items():
            g = gram_hash(h, k, M1)
            if not g.size:
                continue
            pos = np.searchsorted(s1, g); pos[pos >= s1.size] = 0
            m = np.nonzero(s1[pos] == g)[0]
            if not m.size:
                continue
            d = np.searchsorted(offs, m, side="right") - 1
            ok = m + k <= offs[d + 1]
            m, d = m[ok], d[ok]
            if not m.size:
                continue
            g2 = gram_hash_at(h, m, k, M2)
            p = pos[m]
            ok = s2[p] == g2
            np.bitwise_or.at(am, d[ok], smask[p[ok]])
            ex[d[ok]] = True
        for di, fis in hit_fids.items():  # whole-field containment (attribution only; the doc is dropped anyway)
            s = " " + " ".join(wl[di]) + " "
            if any((" " + self.fields[fi] + " ") in s for fi in fis):
                ex[di] = True
        return am, sm, ex


def mask_names(mask):
    return [b for b in BENCHES if int(mask) & BIT[b]]


# ---------------------------------------------------------------- trainer renderer (lifted verbatim, as math_merge/trainer_render.py)
TRAINER = "/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/8b/source_releaseB9ls3_lanamath_chat_20261112/train_simplex_gpt.py"
TOKDIR = "/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer"
WANT_FUNCS = ("normalize_chat_role", "normalize_chat_text", "canonical_message_content_text", "normalize_chat_messages")


def load_renderer():
    import pickle
    from typing import Any
    from tokenizers import Tokenizer
    src = Path(TRAINER).read_text()
    tree = ast.parse(src)
    pieces = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
            pieces[node.name] = ast.get_source_segment(src, node)
        if isinstance(node, ast.ClassDef) and node.name == "JsonTokenizer":
            pieces[node.name] = ast.get_source_segment(src, node)
    assert len(pieces) == len(WANT_FUNCS) + 1, sorted(pieces)
    ns = {"json": json, "re": re, "pickle": pickle, "Path": Path, "Any": Any, "Tokenizer": Tokenizer,
          "JinjaEnvironment": None, "__name__": "lc_render_ns"}
    exec("from __future__ import annotations\n", ns)
    for name in WANT_FUNCS + ("JsonTokenizer",):
        exec(compile(pieces[name], f"<trainer:{name}>", "exec"), ns)
    tok = ns["JsonTokenizer"](TOKDIR)
    receipt = dict(trainer=TRAINER, trainer_sha256=sha_file(TRAINER),
                   pieces_sha256={k: hashlib.sha256(v.encode()).hexdigest() for k, v in sorted(pieces.items())},
                   tokenizer_json_sha256=sha_file(Path(TOKDIR) / "tokenizer.json"), eos_token_id=tok.eos_token_id)
    return ns, tok, receipt


def render_pair(ns, tok, raw_messages, template="nemotron"):
    """mirror of ParquetTokenStream._sft_docs_from_messages for the last assistant turn (single-turn rows)"""
    messages = ns["normalize_chat_messages"](raw_messages)
    if not messages:
        return None
    asst = [i for i, m in enumerate(messages) if m["role"] == "assistant"]
    if not asst:
        return None
    ai = asst[-1]
    prefix_messages = messages[:ai]
    if not any(m["role"] == "user" for m in prefix_messages):
        return None
    full_messages = messages[: ai + 1]
    target_body = str(messages[ai].get("content") or "").lstrip()
    turn_thinking = target_body.startswith("<think>") and not target_body.startswith("<think></think>")
    prefix_str = tok.render_chat(prefix_messages, add_generation_prompt=True, template=template, enable_thinking=turn_thinking)
    full_str = tok.render_chat(full_messages, add_generation_prompt=False, template=template)
    return messages, prefix_str, full_str, turn_thinking

"""Driver: extract functions, run them in the sandbox twice (two hash seeds), select cases, render, decontaminate.
(Claude claude_lx_, 2026-11-14). The driver never executes snippet code; lx_sandbox.py subprocesses do.

Usage:
  lx_build.py --units UNITS.tsv --chunk i --nchunks K --out OUT --refs bench_refs.json --shm SHMDIR [--workers W]
UNITS.tsv lines: source<TAB>parquet_path<TAB>row_group<TAB>start_row<TAB>n_rows(0=all)
Writes OUT/units/<unit_key>.jsonl.gz (one record per kept function) and OUT/units/<unit_key>.stats.json.
"""
import argparse
import collections
import gzip
import json
import multiprocessing as mp
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lx_common as C  # noqa: E402

PY = sys.executable
SEEDS = ("0", "918273645")
# Extra hash seeds for functions that use sets: str hashing is randomized per process, so set iteration order (and
# anything derived from it) can change between runs. Such functions must agree under all of these seeds.
EXTRA_SEEDS = ("17", "424242", "31337", "271828")
FENCE = re.compile(r"```(?:python|py|Python)?[ \t]*\n(.*?)```", re.S)
def same_value(a, b):
    """Run-to-run determinism: identical repr, or equal literal values (e.g. sets displayed sorted)."""
    if a == b:
        return True
    try:
        return C.ast.literal_eval(a) == C.ast.literal_eval(b)
    except Exception:
        return False


TRIVIAL_OUT = {"None", "True", "False", "''", "[]", "{}", "()", "0", "set()", "1", "-1", "0.0"}


# ------------------------------------------------------------------------------------------ source rows
def _rg(pf, rg, cols, start, limit):
    t = pf.read_row_group(rg, columns=cols)
    if start or limit:
        t = t.slice(start, limit if limit else None)
    return t.to_pylist()


def rows_of(source, path, rg, start, limit):
    pf = pq.ParquetFile(path) if source != "synth" else None
    if source == "kodcode":
        t = _rg(pf, rg, ["question_id", "solution", "test", "test_info", "filter_reason", "subset"], start, limit)
        for r in t:
            if r.get("filter_reason"):
                continue
            names = [x["function_name"] for x in (r.get("test_info") or []) if x.get("function_name")]
            yield "kodcode:" + r["question_id"], r["solution"] or "", r["test"] or "", names
    elif source == "oci":
        t = _rg(pf, rg, ["id", "output", "unit_tests"], start, limit)
        for r in t:
            try:
                tests = "\n".join(json.loads(r["unit_tests"]))
            except Exception:
                continue
            blocks = FENCE.findall(r["output"] or "")
            src = "\n\n".join(blocks) if blocks else (r["output"] or "")
            yield "oci:" + r["id"], src, tests, []
    elif source == "synth":
        import lx_synth
        for i in range(start, start + limit):
            code, test = lx_synth.gen_program("lx_synth:%s:%d" % (path, i))
            if code:
                yield "synth:%s:%d" % (path, i), code, test, ["f"]
    elif source == "l3":
        t = _rg(pf, rg, ["uuid", "solution", "test"], start, limit)
        for r in t:
            yield "l3py:" + r["uuid"], r["solution"] or "", r["test"] or "", []
    else:
        raise ValueError(source)


# ------------------------------------------------------------------------------------------- sandbox
class Sandbox:
    def __init__(self, shm, seed, use_unshare):
        self.shm, self.seed, self.use_unshare = shm, seed, use_unshare
        self.p = None
        self.start()

    def start(self):
        d = Path(self.shm) / ("w%d_s%s" % (os.getpid(), self.seed))
        d.mkdir(parents=True, exist_ok=True)
        env = {"PYTHONHASHSEED": self.seed, "PATH": "/usr/bin:/bin", "HOME": str(d), "TMPDIR": str(d),
               "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C.UTF-8", "OMP_NUM_THREADS": "1"}
        cmd = [PY, "-I", "-S", str(HERE / "lx_sandbox.py")]
        if self.use_unshare:
            cmd = ["unshare", "-rn"] + cmd
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  cwd=str(d), env=env, text=True, bufsize=1)

    def run(self, task):
        for attempt in range(2):
            try:
                self.p.stdin.write(json.dumps(task) + "\n")
                self.p.stdin.flush()
                line = self.p.stdout.readline()
                if line:
                    return json.loads(line)
            except Exception:
                pass
            try:
                self.p.kill()
            except Exception:
                pass
            self.start()
        return {"fatal": "sandbox_dead"}

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=5)
        except Exception:
            self.p.kill()


# ------------------------------------------------------------------------------------------ decontam
class Decon:
    def __init__(self, refs_path):
        R = json.load(open(refs_path))
        owners = collections.defaultdict(set)
        self.gram_words = {}
        for t in R["texts"]:
            w = C.norm_words(t["text"])
            for g in C.grams_list(w):
                owners[hash(g)].add((t["bench"], t["item"]))
                self.gram_words[hash(g)] = g  # verify hits word-by-word (no hash-collision drops)
        self.gram = {}
        for h, ow in owners.items():
            per = collections.Counter(b for b, _ in ow)
            self.gram[h] = (sorted(ow)[0], max(per.values()))  # (an owner, max #items of one bench sharing it)
        short = sorted({(f[k], f["bench"], f["item"]) for f in R["funcs"] for k in ("norm", "norm_f")
                        if f.get(k) and 2 <= len(f[k].split()) < C.N_GRAM})
        self.short = collections.defaultdict(list)  # first two words -> [(word tuple, bench, item)]
        for nrm, b, it in short:
            w = tuple(nrm.split())
            self.short[w[:2]].append((w, b, it))
        self.canon = {}
        for f in R["funcs"]:
            if f.get("canon"):
                for kind, h in zip(("exact", "alpha", "body"), f["canon"]):
                    self.canon.setdefault((kind, h), (f["bench"], f["item"]))

    def check_text(self, text, short=False):
        """None or (reason, bench, item, boilerplate_flag). short=True also tests the <13-word benchmark
        functions for exact (normalized) containment; longer functions are covered by the 13-gram test."""
        w = C.norm_words(text)
        for i in range(len(w) - C.N_GRAM + 1):
            h = hash(tuple(w[i:i + C.N_GRAM]))
            if h in self.gram:
                (b, it), df = self.gram[h]
                if self.gram_words.get(h) is None or self.gram_words[h] == tuple(w[i:i + C.N_GRAM]):
                    return ("gram13", b, it, df >= 3)
        if short:
            for i in range(len(w) - 1):
                for pw, b, it in self.short.get((w[i], w[i + 1]), ()):
                    if tuple(w[i:i + len(pw)]) == pw:
                        return ("exact_func", b, it, False)
        return None

    def check_canon(self, cf):
        if not cf:
            return None
        for kind, h in zip(("exact", "alpha", "body"), cf):
            hit = self.canon.get((kind, h))
            if hit:
                return ("ast_" + kind, hit[0], hit[1], False)
        return None


# ------------------------------------------------------------------------------------------ per-unit
G = {}


def _init(refs, shm, use_unshare):
    G["decon"] = Decon(refs)
    G["sb"] = [Sandbox(shm, s, use_unshare) for s in SEEDS]
    G["sbx"] = [Sandbox(shm, s, use_unshare) for s in EXTRA_SEEDS]


def uses_sets(code):
    try:
        t = C.ast.parse(code)
    except Exception:
        return True
    for n in C.ast.walk(t):
        if isinstance(n, (C.ast.Set, C.ast.SetComp)):
            return True
        if isinstance(n, C.ast.Name) and n.id in ("set", "frozenset"):
            return True
        if isinstance(n, C.ast.Attribute) and n.attr in ("union", "intersection", "difference",
                                                         "symmetric_difference", "isdisjoint", "issubset",
                                                         "issuperset", "keys_view"):
            return True
    return False


def trace_pref(v):
    """Prefer non-trivial outputs and walk-throughs of moderate length (about 6-40 executed lines)."""
    n = v["n_line"]
    return (v["out"] in TRIVIAL_OUT, n > 60, n < 5, abs(n - 18))


def select_cases(fid, valid):
    """valid: list of dict(inp, out, seed, trace_text, n_line). Returns list of case dicts with fmt."""
    rng = C.stable_rng("sel:" + fid)
    cases, used = [], set()
    tr = [v for v in valid if v.get("thought") and v["n_line"] >= 2]
    if tr:
        tr.sort(key=trace_pref)
        pick = tr[0] if (len(tr) == 1 or rng.random() < 0.6) else tr[1]
        cases.append(dict(fmt="trace", **pick))
        used.add(pick["inp"])
    inf = [v for v in valid if v["out"] not in TRIVIAL_OUT and v["inp"] not in used]
    if inf:
        pick = inf[rng.randrange(len(inf))]
        cases.append(dict(fmt="in", **pick))
        used.add(pick["inp"])
    rest = [v for v in valid if v["inp"] not in used]
    rng.shuffle(rest)
    # prefer one mutated and one test-derived input, and distinct outputs
    rest.sort(key=lambda v: (v["out"] in TRIVIAL_OUT,))
    outs_seen = set()
    for want_seed in (False, True):
        for v in rest:
            if v["seed"] == want_seed and v["inp"] not in used and v["out"] not in outs_seen:
                cases.append(dict(fmt="out", **v))
                used.add(v["inp"])
                outs_seen.add(v["out"])
                break
    for c in cases:
        c.pop("events", None)
    return cases


def process_unit(u):
    source, path, rg, start, limit = u
    try:
        if source == "synth":
            return process_unit_inner(u, "%s__%s__r%07d" % (source, path, start))
        return process_unit_inner(u, None)
    except Exception as e:  # never let one unit kill the run; the unit is retried on resubmission
        import traceback
        return "ERROR:%s:%s:%d:%d" % (source, path, rg, start), {"unit_error": 1,
                                                                 "err": traceback.format_exc()[-600:]}


def process_unit_inner(u, key0):
    source, path, rg, start, limit = u
    key = key0 or "%s__%s__rg%03d_r%06d" % (source, Path(path).stem, rg, start)
    outp = Path(G["out"]) / "units" / (key + ".jsonl.gz")
    if outp.exists() and (outp.with_suffix("").with_suffix(".stats.json")).exists():
        return key, "skip"
    st = collections.Counter()
    tm = collections.Counter()
    t0 = time.time()
    recs = []
    sbA, sbB = G["sb"]
    dec = G["decon"]
    n = 0
    for uid, src, test, names in rows_of(source, path, rg, start, limit):
        n += 1
        st["rows"] += 1
        target = None
        for nm in names:
            if re.search(r"\bdef\s+%s\s*\(" % re.escape(nm), src):
                target = nm
                break
        if target is None:
            target = C.pick_target(src, test)
        if not target:
            st["drop_no_target"] += 1
            continue
        tX = time.time()
        code, info = C.extract_function(src, target)
        tm["extract"] += time.time() - tX
        if code is None:
            st["drop_" + info.split(":")[0]] += 1
            continue
        seeds = C.inputs_from_tests(test, target, max_n=6)
        if not seeds:
            st["drop_no_literal_inputs"] += 1
            continue
        muts = C.mutate_inputs(seeds, uid, n_want=4)
        inputs = [s for _, _, s in seeds] + [s for _, _, s in muts]
        is_seed = [True] * len(seeds) + [False] * len(muts)
        st["functions_extracted"] += 1
        st["inputs_tried"] += len(inputs)
        tA = time.time()
        ra = sbA.run({"id": uid, "code": code, "inputs": inputs, "trace": False})
        tm["sbA"] += time.time() - tA
        if "fatal" in ra:
            st["drop_fatal_" + ra["fatal"].split(":")[0]] += 1
            continue
        okA = [i for i, r in enumerate(ra["res"]) if r.get("ok")]
        for r in ra["res"]:
            if not r.get("ok"):
                st["input_err_" + r.get("err", "?")] += 1
        if not okA:
            st["drop_no_ok_input"] += 1
            continue
        tB = time.time()
        rb = sbB.run({"id": uid, "code": code, "inputs": [inputs[i] for i in okA], "trace": True})
        tm["sbB"] += time.time() - tB
        if "fatal" in rb:
            st["drop_fatal_B_" + rb["fatal"].split(":")[0]] += 1
            continue
        valid = []
        tR = time.time()
        for j, i in enumerate(okA):
            a, b = ra["res"][i], rb["res"][j]
            if not b.get("ok") or not same_value(a["out"], b["out"]):
                st["input_nondeterministic"] += 1
                continue
            v = {"inp": inputs[i], "out": a["out"], "seed": is_seed[i], "us": a.get("us", 0),
                 "thought": None, "n_line": 0, "events": None}
            if "trace" in b:
                th, nl = C.render_trace(code, inputs[i], b["out"], b["trace"])
                if th is not None:
                    v["thought"], v["n_line"], v["events"] = th, nl, b["trace"]
                    v["out"] = b["out"]
                else:
                    st["trace_render_" + nl] += 1
            else:
                st["trace_" + b.get("trace_err", "missing")] += 1
            valid.append(v)
        tm["render"] += time.time() - tR
        hashy = uses_sets(code)
        if hashy and valid:
            st["functions_set_multiseed"] += 1
            tX = time.time()
            keep = [True] * len(valid)
            for sbx in G["sbx"]:
                rx = sbx.run({"id": uid, "code": code, "inputs": [v["inp"] for v in valid], "trace": False})
                if "fatal" in rx:
                    keep = [False] * len(valid)
                    break
                for k, (v, r) in enumerate(zip(valid, rx["res"])):
                    if not r.get("ok") or not same_value(v["out"], r["out"]):
                        keep[k] = False
            tm["sbX"] += time.time() - tX
            st["input_nondeterministic_multiseed"] += keep.count(False)
            valid = [v for v, k in zip(valid, keep) if k]
        # trace determinism: re-trace the best trace candidates under seed A and require identical events
        cand = sorted([k for k, v in enumerate(valid) if v["thought"] and v["n_line"] >= 2],
                      key=lambda k: trace_pref(valid[k]))[:2]
        if cand:
            tC = time.time()
            rc = sbA.run({"id": uid, "code": code, "inputs": [valid[k]["inp"] for k in cand], "trace": True})
            tm["sbC"] += time.time() - tC
            okc = set()
            if "fatal" not in rc:
                for k, r in zip(cand, rc["res"]):
                    if r.get("ok") and r.get("trace") == valid[k]["events"]:
                        okc.add(k)
            if hashy and okc:  # set-using functions: the walk-through must also agree under 3 more seeds
                for sbx in G["sbx"][:3]:
                    ks = sorted(okc)
                    rx = sbx.run({"id": uid, "code": code, "inputs": [valid[k]["inp"] for k in ks], "trace": True})
                    for k, r in zip(ks, rx.get("res", [{}] * len(ks))):
                        if not (r.get("ok") and r.get("trace") == valid[k]["events"]):
                            okc.discard(k)
            for k, v in enumerate(valid):
                if v["thought"] and k not in okc:
                    if k in cand:
                        st["trace_nondeterministic"] += 1
                    v["thought"], v["n_line"] = None, 0
        for v in valid:
            v.pop("events", None)
        if not valid:
            st["drop_no_valid_input"] += 1
            continue
        st["inputs_valid"] += len(valid)
        # decontamination of the function itself
        tD = time.time()
        cf = C.canon_forms(code)
        hit = dec.check_canon(cf) or dec.check_text(code, short=True)
        tm["decon"] += time.time() - tD
        if hit:
            st["decon_func_" + hit[0]] += 1
            st["decon_func_bench_" + hit[1]] += 1
            if hit[3]:
                st["decon_func_boilerplate_gram"] += 1
            continue
        cases = select_cases(uid, valid)
        kept = []
        for c in cases:
            if c["fmt"] == "out":
                txt = C.block_out(code, c["inp"], c["out"])
            elif c["fmt"] == "in":
                txt = C.block_in(code, c["inp"], c["out"])
            else:
                txt = C.block_trace(code, c["inp"], c["out"], c["thought"])
            h = dec.check_text(txt)
            if h:
                st["decon_case_" + h[0]] += 1
                st["decon_case_bench_" + h[1]] += 1
                if h[3]:
                    st["decon_case_boilerplate_gram"] += 1
                continue
            c["text"] = txt
            kept.append(c)
        if not kept:
            continue
        for c in kept:
            st["cases_" + c["fmt"]] += 1
        st["functions_kept"] += 1
        recs.append({"uid": uid, "source": source, "func_hash": cf[1] if cf else C.sha1(code),
                     "code": code, "n_valid": len(valid),
                     "cases": [{"fmt": c["fmt"], "inp": c["inp"], "out": c["out"], "seed": c["seed"],
                                "n_steps": c["n_line"] if c["fmt"] == "trace" else 0, "text": c["text"]}
                               for c in kept]})
    tmp = outp.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, outp)
    st["seconds"] = round(time.time() - t0, 1)
    for k, v in tm.items():
        st["sec_" + k] = round(v, 2)
    json.dump(dict(st), open(outp.with_suffix("").with_suffix(".stats.json"), "w"))
    return key, dict(st)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", required=True)
    ap.add_argument("--chunk", type=int, default=0)
    ap.add_argument("--nchunks", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--shm", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-seconds", type=float, default=1e9)
    ap.add_argument("--no-unshare", action="store_true")
    a = ap.parse_args()
    units = []
    for i, line in enumerate(open(a.units)):
        if not line.strip():
            continue
        if i % a.nchunks != a.chunk:
            continue
        s, p, rg, st0, lim = line.rstrip("\n").split("\t")
        units.append((s, p, int(rg), int(st0), int(lim)))
    (Path(a.out) / "units").mkdir(parents=True, exist_ok=True)
    use_unshare = False
    if not a.no_unshare:
        try:
            use_unshare = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=10).returncode == 0
        except Exception:
            use_unshare = False
    print("units=%d workers=%d unshare=%s shm=%s" % (len(units), a.workers, use_unshare, a.shm), flush=True)
    G["out"] = a.out
    t0 = time.time()
    tot = collections.Counter()
    ctx = mp.get_context("fork")
    with ctx.Pool(a.workers, initializer=_init, initargs=(a.refs, a.shm, use_unshare)) as pool:
        for k, (key, st) in enumerate(pool.imap_unordered(process_unit, units)):
            if isinstance(st, dict):
                tot.update({x: y for x, y in st.items() if isinstance(y, (int, float))})
                if st.get("unit_error"):
                    print("UNIT ERROR", key, st.get("err"), flush=True)
            if k % 10 == 0 or k == len(units) - 1:
                print("[%s] %d/%d %s rows=%d kept_fn=%d cases=%d el=%.0fs" % (
                    time.strftime("%H:%M:%S"), k + 1, len(units), key, tot["rows"], tot["functions_kept"],
                    tot["cases_out"] + tot["cases_in"] + tot["cases_trace"], time.time() - t0), flush=True)
            if time.time() - t0 > a.max_seconds:
                print("max-seconds reached; stopping (finished units are kept)", flush=True)
                pool.terminate()
                break
    print(json.dumps(dict(tot), indent=0, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()

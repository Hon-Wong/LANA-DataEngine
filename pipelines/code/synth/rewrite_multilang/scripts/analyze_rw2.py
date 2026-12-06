#!/usr/bin/env python3
"""Rewrite pilot read-out (Claude 623cf627 rewrite agent, 2026-11-28). Text only; nothing generated is executed here.

Per language x think mode: requests, generation success (status ok, not truncated, non-empty), parse success (exec_s3 parse_row),
execution pass (passes twice), mutant kill (kept by the executor), decontam drop (decontam_render.py rules: exact prompt match or
any shared 13-token window with the benchmark index), kept rows, mean kept tokens (Nemotron-3 tokenizer on the rendered document),
seed-name retention (share of the seed's function/method names that are still defined in the solution, and still present as
identifiers), plus the original S3 runner's kill result on the same tasks for comparison. Fleet throughput per mode: output
tokens/s per instance, overall (first dispatch -> last completion) and saturated (first -> last dispatch, tokens spread uniformly
over each request's lifetime).
Writes OUT/yield.json, OUT/kept_{nothink,think}.jsonl (decontam-passed), OUT/spot_<lang>.jsonl (15 random kept rows with the seed).
v2 copy: parse_row from exec_rw2; env RW_EXEC_DIR selects the executor result dir (default exec_rw). Note: ml_runner_killed
compares against the old one-file runner. Usage: analyze_rw2.py PILOT_DIR SEED_DIR OUT_DIR"""
import collections, glob, json, os, random, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from exec_rw2 import parse_row  # noqa: E402  (v2: labelled fences, SOLUTION+TESTS without PROMPT)
import decontam_render as dr  # noqa: E402  (unchanged codesyn copy)
from seeds_rw import def_names, class_names  # noqa: E402

TOK = "/leonardo_work/EUHPC_E07_125/han/data/nemotron_model_tokenizers/Nemotron-3-v3-tokenizer/tokenizer.json"
LANGS = ["cpp", "java", "js", "ts", "php", "csharp", "go", "sh"]
MODES = ["nothink", "think"]


def load_jsonl(p):
    out = []
    if os.path.exists(p):
        for l in open(p):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


def throughput(rows):
    rows = [r for r in rows if r.get("status") == "ok" and r.get("t0") and (r.get("usage") or {}).get("completion_tokens")]
    if not rows:
        return {}
    inst = len({r["instance"] for r in rows})
    tok = sum(r["usage"]["completion_tokens"] for r in rows)
    a, b_all, b_disp = min(r["t0"] for r in rows), max(r["t1"] for r in rows), max(r["t0"] for r in rows)
    sat = 0.0
    if b_disp - a > 60:
        for r in rows:
            d = max(r["t1"] - r["t0"], 1e-3)
            sat += r["usage"]["completion_tokens"] * max(0.0, min(r["t1"], b_disp) - max(r["t0"], a)) / d
        sat = sat / (b_disp - a) / inst
    return dict(instances=inst, rows=len(rows), completion_tokens=tok,
                mean_completion_tokens=round(tok / len(rows)), mean_prompt_tokens=round(sum(r["usage"]["prompt_tokens"] for r in rows) / len(rows)),
                wall_s=round(b_all - a), tok_per_s_per_instance_overall=round(tok / max(b_all - a, 1) / inst),
                tok_per_s_per_instance_saturated=round(sat) if sat else None, saturated_window_s=round(b_disp - a))


def main():
    pilot, seed_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out, exist_ok=True)
    seeds = {}
    for lang in LANGS:
        for s in load_jsonl(os.path.join(seed_dir, "seeds_%s.jsonl" % lang)):
            seeds[s["id"]] = s
    gen = {m: load_jsonl(os.path.join(pilot, "gen_%s.jsonl" % m)) for m in MODES}
    reqs = {m: load_jsonl(os.path.join(seed_dir, "..", "requests", "requests_%s.jsonl" % m)) for m in MODES}
    res = {}
    for runner, sub in (("rw", os.environ.get("RW_EXEC_DIR", "exec_rw")), ("ml", "exec_ml")):
        res[runner] = {}
        for p in glob.glob(os.path.join(pilot, sub, "shard_*", "results.jsonl")):
            for r in load_jsonl(p):
                res[runner][r["id"]] = r
    idx, prompts, nfiles = dr.build_index()
    try:
        from tokenizers import Tokenizer
        tk = Tokenizer.from_file(TOK)
        ntok = lambda s: len(tk.encode(s, add_special_tokens=False).ids)
        tok_src = "nemotron3_v3"
    except Exception as e:  # noqa: BLE001
        ntok = lambda s: round(len(s.encode()) * 0.28)
        tok_src = "bytes*0.28 (%s)" % repr(e)[:80]
    table = {}
    kept_out = {m: open(os.path.join(out, "kept_%s.jsonl" % m), "w") for m in MODES}
    kept_rows = collections.defaultdict(list)
    for m in MODES:
        last = {}
        for r in gen[m]:  # one row per id: the last ok row wins (resumable client)
            if r["id"] not in last or r.get("status") == "ok":
                last[r["id"]] = r
        nreq = collections.Counter((q["meta"]["lang"]) for q in reqs[m])
        for lang in LANGS:
            c = collections.Counter(requests=nreq[lang])
            names_def, names_id, out_tok, sol_bytes, test_checks = [], [], [], [], []
            for r in (x for x in last.values() if (x.get("meta") or {}).get("lang") == lang):
                c["returned"] += 1
                if r.get("status") != "ok":
                    c["gen_error"] += 1; continue
                if r.get("finish_reason") == "length":
                    c["gen_truncated"] += 1; continue
                if not (r.get("content") or "").strip():
                    c["gen_empty"] += 1; continue
                c["gen_ok"] += 1
                t, why = parse_row(r)
                if not t:
                    c["parse_" + why] += 1; continue
                c["parse_ok"] += 1
                e, e0 = res["rw"].get(r["id"]), res["ml"].get(r["id"])
                if not e:
                    c["exec_missing"] += 1; continue
                if not e["passed"]:
                    c["exec_" + e["status"]] += 1; continue
                c["exec_pass"] += 1
                if e0 and e0.get("passed") and e0.get("killed"):
                    c["ml_runner_killed"] += 1
                if not e["killed"]:
                    c["weak_tests"] += 1; continue
                c["mutant_killed"] += 1
                full, prompt = dr.task_text("rw", t)
                if " ".join(dr.norm_tokens(prompt)) in prompts:
                    c["decontam_exact"] += 1; continue
                if dr.grams(dr.norm_tokens(full)) & idx:
                    c["decontam_13gram"] += 1; continue
                c["kept"] += 1
                doc = dr.render_s3(t)
                n = ntok(doc)
                out_tok.append(n); sol_bytes.append(len(t["solution"].encode()))
                sd = seeds.get(r["id"].split("_", 1)[1], {})
                sn = [x for x in (sd.get("names") or (r.get("meta") or {}).get("seed_names") or []) if x not in ("main", "Main")]  # entry points are removed by rule
                if sn:
                    dn = set(def_names(lang, t["solution"])) | set(class_names(t["solution"]))
                    names_def.append(sum(x in dn for x in sn) / len(sn))
                    names_id.append(sum(bool(re.search(r"(?<![\w$])" + re.escape(x) + r"(?![\w$])", t["solution"])) for x in sn) / len(sn))
                test_checks.append(len(re.findall(r"assert|Fatalf|Errorf|throw new|exit 1|AssertionError|Exception\(", t["tests"])))
                row = dict(t, mode=m, tokens=n, seed_id=sd.get("id"), reasoning_chars=r.get("reasoning_chars"),
                           completion_tokens=(r.get("usage") or {}).get("completion_tokens"))
                kept_out[m].write(json.dumps(row) + "\n")
                kept_rows[lang].append(row)
            mean = lambda v: round(sum(v) / len(v), 3) if v else None
            c = dict(c)
            c.update(kept_tokens=sum(out_tok), mean_kept_tokens=round(sum(out_tok) / len(out_tok)) if out_tok else None,
                     mean_solution_bytes=round(sum(sol_bytes) / len(sol_bytes)) if sol_bytes else None,
                     seed_name_defined=mean(names_def), seed_name_present=mean(names_id), mean_test_checks=mean(test_checks))
            table["%s:%s" % (lang, m)] = c
    rng = random.Random(20261128)
    for lang in LANGS:
        rows = kept_rows[lang][:]
        rng.shuffle(rows)
        with open(os.path.join(out, "spot_%s.jsonl" % lang), "w") as f:
            for r in rows[:15]:
                sd = seeds.get(r.get("seed_id") or "", {})
                f.write(json.dumps(dict(id=r["id"], mode=r["mode"], seed=sd.get("text"), seed_names=sd.get("names"), prompt=r["prompt"],
                                        solution=r["solution"], tests=r["tests"], tokens=r["tokens"])) + "\n")
    rep = dict(tokenizer=tok_src, decontam_index=dict(files=nfiles, grams=len(idx), prompts=len(prompts)), table=table,
               throughput={m: throughput(gen[m]) for m in MODES})
    json.dump(rep, open(os.path.join(out, "yield.json"), "w"), indent=1)
    print(json.dumps(rep["throughput"]))
    for k, v in table.items():
        print(k, json.dumps(v))


if __name__ == "__main__":
    main()

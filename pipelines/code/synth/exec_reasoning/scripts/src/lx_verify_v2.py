"""Independent re-check of packed documents (Claude claude_lx_, 2026-11-14): sample docs from the final parquet shards,
split each into its [PYTHON]/[ANSWER] cases, and execute `code` + the [ANSWER] assertion in the sandbox under a third
hash seed. Also re-runs the 13-gram / AST decontamination on the sampled cases. Usage:
  lx_verify.py --dest DEST --refs bench_refs.json --shm SHMDIR --prompts prompts.py --n 3000
"""
import argparse, collections, glob, json, random, re, subprocess, sys
from pathlib import Path
import pyarrow.parquet as pq
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lx_common as C  # noqa
import lx_build as B  # noqa  (Decon, Sandbox)
PREFIXES = []

CASE = re.compile(r"\[PYTHON\]\n(.*?)\nassert f\((.*?)\) == (.*?)\n\[/PYTHON\]\n(?:\[THOUGHT\]\n(.*?)\n\[/THOUGHT\]\n)?"
                  r"\[ANSWER\]\n(assert f\(.*?\) == .*?)\n\[/ANSWER\]", re.S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--shm", required=True)
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--prompts", required=True)
    ap.add_argument("--group-suffix", default="")
    a = ap.parse_args()
    global PREFIXES
    T = C.load_official_templates(a.prompts)
    PREFIXES = sorted({v["prefix"] for v in T.values()}, key=len, reverse=True)
    dec = B.Decon(a.refs)
    un = subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0
    sb = B.Sandbox(a.shm, "4242", un)
    sb2 = B.Sandbox(a.shm, "99991", un)  # two fresh hash seeds, neither used during the build
    rep = {}
    for g in [x + a.group_suffix for x in ("code_exec_out", "code_exec_in", "code_exec_trace", "code_exec_synth")]:
        files = sorted(glob.glob("%s/%s/part_*.parquet" % (a.dest, g)))
        rng = random.Random("verify:" + g)
        st = collections.Counter()
        docs = []
        for p in rng.sample(files, min(len(files), 8)):
            t = pq.read_table(p, columns=["text", "format"]).to_pylist()
            docs += rng.sample(t, min(len(t), a.n // min(len(files), 8) + 1))
        for d in docs[:a.n]:
            st["docs"] += 1
            body = d["text"]
            for pre in PREFIXES:
                if body.startswith(pre):
                    body = body[len(pre):]
                    st["official_prefix_stripped"] += 1
                    break
            for code, q_in, q_out, thought, ans in CASE.findall(body):
                st["cases"] += 1
                r = sb.run({"id": "v", "code": code, "checks": [ans]})
                r2 = sb2.run({"id": "v", "code": code, "checks": [ans]})
                ok = "res" in r and r["res"][0].get("ok") and "res" in r2 and r2["res"][0].get("ok")
                st["assert_pass" if ok else "assert_FAIL"] += 1
                if not ok and st["assert_FAIL"] <= 3:
                    st.setdefault  # keep counters simple
                    print("FAIL", g, json.dumps(r)[:200], ans[:200], flush=True)
                hit = dec.check_canon(C.canon_forms(code)) or dec.check_text(code, short=True) or \
                    dec.check_text(body[body.find(code):body.find(ans) + len(ans)])
                st["decon_hit" if hit else "decon_clean"] += 1
        rep[g] = dict(st)
        print(g, json.dumps(dict(st)), flush=True)
    sb.close()
    sb2.close()
    json.dump(rep, open(Path(a.dest) / "_receipts" / "verify_sample.json", "w"), indent=1)


if __name__ == "__main__":
    main()

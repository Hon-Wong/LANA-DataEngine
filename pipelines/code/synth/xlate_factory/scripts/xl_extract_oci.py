#!/usr/bin/env python3
"""Translation factory stage A for OpenCodeInstruct (nvidia/OpenCodeInstruct, 5M rows; Claude 623cf627, 2026-11-30).
Maps an OCI row onto the KodCode row shape and reuses xl_extract.extract / render unchanged:
  question = input; solution = first ```python block of output; test = the unit_tests asserts at module level.
Pre-filter (before extraction): every unit test passed in OCI's own execution (tests_execution_status all "pass",
average_test_score == 1) and the OCI LLM judgement scores 5 on requirement_conformance and logical_correctness.
usage: xl_extract_oci.py OUT_DIR PARQUET [...] --prefix LETTERS [--limit N] [--multi] [--strip-trailing] [--data-fences]  -> same outputs as xl_extract.py"""
import hashlib, importlib.util, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("xx", os.path.join(HERE, "xl_extract.py"))
xx = importlib.util.module_from_spec(spec); spec.loader.exec_module(xx)
BLOCK = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


def to_row(r):
    try:
        st = json.loads(r["tests_execution_status"] or "[]")
        ut = json.loads(r["unit_tests"] or "[]")
        jd = json.loads(r["llm_judgement"] or "{}")
    except (ValueError, TypeError):
        raise xx.Reject("oci_bad_json")
    if not ut or len(st) != len(ut) or any(s != "pass" for s in st) or (r["average_test_score"] or 0) < 1.0:
        raise xx.Reject("oci_tests_not_all_pass")
    if any((jd.get(k) or {}).get("score") != 5 for k in ("requirement_conformance", "logical_correctness")):
        raise xx.Reject("oci_judgement_below_5")
    m = BLOCK.search(r["output"] or "")
    if not m:
        raise xx.Reject("oci_no_code_block")
    return dict(question=r["input"], solution=m.group(1), test="\n".join(t.strip() for t in ut) + "\n")


def main():
    import pyarrow.parquet as pq
    argv = sys.argv[1:]
    limit, prefix = None, None
    if "--prefix" in argv:
        i = argv.index("--prefix"); prefix = argv[i + 1]; del argv[i:i + 2]
    assert prefix and re.fullmatch(r"[A-Za-z]+", prefix), prefix
    if "--limit" in argv:
        i = argv.index("--limit"); limit = int(argv[i + 1]); del argv[i:i + 2]
    if "--multi" in argv:  # helper functions allowed (xl_extract v3)
        xx.MULTI = True; argv.remove("--multi")
    if "--strip-trailing" in argv:  # xl_extract v4
        xx.STRIP_TRAILING = True; argv.remove("--strip-trailing")
    if "--data-fences" in argv:  # xl_extract v4
        xx.DATA_FENCES = True; argv.remove("--data-fences")
    out, files = argv[0], argv[1:]
    os.makedirs(f"{out}/originals", exist_ok=True)
    rec = open(f"{out}/problems.jsonl", "w")
    stats, n, kept = {}, 0, 0
    cols = ["id", "input", "output", "domain", "generation_algorithm", "llm_judgement", "unit_tests", "tests_execution_status",
            "average_test_score"]
    for f in files:
        pf = pq.ParquetFile(f)
        for rg in range(pf.num_row_groups):
            if limit is not None and n >= limit:
                break
            for r in pf.read_row_group(rg, columns=cols).to_pylist():
                if limit is not None and n >= limit:
                    break
                n += 1
                try:
                    p = xx.extract(to_row(r))
                except xx.Reject as e:
                    stats[str(e)] = stats.get(str(e), 0) + 1
                    continue
                except Exception as e:  # noqa: BLE001
                    stats["error:" + type(e).__name__] = stats.get("error:" + type(e).__name__, 0) + 1
                    continue
                kept += 1
                name = f"{prefix}_{kept}_{p['fn']}.py"
                src = xx.render(p)
                open(f"{out}/originals/{name}", "w").write(src)
                rec.write(json.dumps(dict(file=name, question_id="oci:" + r["id"], subset=f"{r['domain']}/{r['generation_algorithm']}",
                                          style="", difficulty="", benchmark_similarity=None, benchmark_task_id="",
                                          sha256=hashlib.sha256(src.encode()).hexdigest(), **p)) + "\n")
    rec.close()
    stats.update(rows=n, kept=kept)
    json.dump(stats, open(f"{out}/extract_stats.json", "w"), indent=1)
    print(json.dumps(stats))


if __name__ == "__main__":
    main()

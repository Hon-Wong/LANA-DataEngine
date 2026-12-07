"""Check a verify/ directory against lana-verify-v1.

    python3 -m lana_de.verify.check <dataset_dir>/verify [--rows row_ids.txt]

Exit code 0 only if: .complete exists, verify_info.json says coverage and verifier self-test hold, every record has
the schema version, program_sha256 matches the program, a negative_control names its mutation, and every log kept in a
file exists. With --rows, coverage is recomputed against the given ids (one per line).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

from .records import SCHEMA_VERSION, load_records
from .votes import VOTE_SCHEMA, load_votes, parse_verdict


def check(verify_dir, rows_file=None):
    errs = []
    info_p = os.path.join(verify_dir, "verify_info.json")
    if not os.path.exists(os.path.join(verify_dir, ".complete")):
        errs.append(".complete missing")
    if not os.path.exists(info_p):
        return errs + ["verify_info.json missing"]
    with open(info_p) as f:
        info = json.load(f)
    if not info.get("coverage_ok"):
        errs.append(f"coverage: {info.get('n_missing')} dataset rows have no record")
    if not info.get("selftest_ok"):
        errs.append("verifier self-test missing or failed")
    if not info.get("votes_required") and not info.get("votes_na_reason"):
        errs.append("no review votes and no reason why they do not apply (top-level rule, 2026-12-07)")
    elif info.get("votes_required"):
        if not info.get("votes_ok"):
            errs.append("rows admitted by execution lack review votes")
        for v in load_votes(verify_dir):
            if v["schema_version"] != VOTE_SCHEMA or v["statement"] not in v["prompt"] or v["answer"] not in v["prompt"]:
                errs.append(f"vote {v['vote_index']} of row {v['row_id']}: schema or prompt does not match statement and answer")
            elif parse_verdict(v["reply"], v["finish_reason"])[0] != v["verdict"]:
                errs.append(f"vote {v['vote_index']} of row {v['row_id']}: stored verdict differs from the reply")
    t = load_records(verify_dir)
    ids = set()
    for i, r in enumerate(t.to_pylist()):
        ids.add(r["row_id"])
        where = f"record {i} (row {r['row_id']}, {r['run_kind']})"
        if r["schema_version"] != SCHEMA_VERSION:
            errs.append(f"{where}: schema_version {r['schema_version']}")
        if hashlib.sha256(r["program"].encode("utf-8")).hexdigest() != r["program_sha256"]:
            errs.append(f"{where}: program_sha256 mismatch")
        if r["run_kind"] == "negative_control" and not r["mutation"]:
            errs.append(f"{where}: negative_control without mutation")
        if r["executed"] and r["exit_code"] is None and not r["timed_out"]:
            errs.append(f"{where}: executed without exit code")
        if r["log_truncated"]:
            for path in json.loads(r["log_ref"] or "{}").values():
                if not os.path.exists(path):
                    errs.append(f"{where}: log file missing {path}")
        if len(errs) > 50:
            errs.append("... stopping after 50 errors")
            return errs
    if rows_file:
        with open(rows_file) as f:
            want = {x.strip() for x in f if x.strip()}
        miss = want - ids
        if miss:
            errs.append(f"--rows: {len(miss)} rows without a record, e.g. {sorted(miss)[:5]}")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("verify_dir")
    ap.add_argument("--rows")
    a = ap.parse_args(argv)
    errs = check(a.verify_dir, a.rows)
    for e in errs:
        print("FAIL", e)
    print("OK" if not errs else f"{len(errs)} problem(s)")
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())

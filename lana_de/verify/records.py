"""Run a program under test and keep the full evidence (lana-verify-v1).

Typical use in a verifier:

    env = Env(image="multipl_e_eval.sif", image_sha256=..., runtime="php", runtime_version="8.1.2",
              flags="-d zend.assertions=1 -d assert.exception=1")
    w = RecordWriter(out_dir + "/verify", prefix=f"w{worker}")
    rec = run_program(row_id=rid, dataset_id="code_xlate_php", pipeline="code.synth.xlate_factory",
                      run_kind="main", run_index=0, program=src, tests=tests, n_cases=5, n_checks=5,
                      env=env, command=["php", "-d", "zend.assertions=1", "-d", "assert.exception=1", "{file}"],
                      workdir=shm_dir, filename="prog.php", timeout_s=30, verifier=verifier_id(__file__),
                      log_dir=out_dir + "/verify/logs")
    w.add(rec)
    ...
    w.close()
    finalize(out_dir + "/verify", dataset_row_ids, needs_negative_control=True, selftest=st)

`workdir` must be node-local memory on compute nodes (/dev/shm/<tag>$SLURM_JOB_ID), never /tmp.
"""
from __future__ import annotations

import datetime as _dt
import glob
import gzip
import hashlib
import json
import os
import resource
import shlex
import signal
import subprocess
import time
from dataclasses import asdict, dataclass

SCHEMA_VERSION = "lana-verify-v1"
RUN_KINDS = ("main", "repeat", "negative_control")
VERDICTS = ("pass", "fail", "error", "timeout", "skipped")
LOG_INLINE_MAX = 1 << 20     # a stream longer than this goes to verify/logs/<sha256>.gz
LOG_HEAD = 64 << 10          # inline head kept when the full log is in a file
MAX_STREAM = 256 << 20       # hard cap per stream; beyond it the run is an error (output_limit)

FIELDS = ["schema_version", "row_id", "dataset_id", "pipeline", "run_kind", "run_index", "executed", "program",
          "program_sha256", "tests", "n_cases", "n_checks", "n_checks_reached", "mutation", "env", "command",
          "exit_code", "timed_out", "duration_s", "stdout", "stderr", "log_truncated", "log_ref", "verdict",
          "verdict_reason", "verifier", "ts"]


@dataclass(frozen=True)
class Env:
    """Where the program ran. `flags` must name the switches that keep checks active."""
    image: str
    image_sha256: str | None
    runtime: str
    runtime_version: str
    flags: str


def _now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verifier_id(script_path: str) -> str:
    """`<script>@<sha256[:12]>` of the runner file that decides verdicts."""
    return f"{os.path.basename(script_path)}@{file_sha256(script_path)[:12]}"


def default_judge(exit_code, stdout, stderr, timed_out):
    if timed_out:
        return "timeout", "time_limit"
    if exit_code == 0:
        return "pass", "exit_0"
    return "fail", f"exit_{exit_code}"


def _keep_log(data: bytes, log_dir: str | None):
    """Return (inline_text, truncated, ref). Long logs are stored whole as <sha256>.gz in log_dir."""
    if len(data) <= LOG_INLINE_MAX:
        return data.decode("utf-8", "replace"), False, None
    if not log_dir:
        raise ValueError(f"log of {len(data)} bytes exceeds {LOG_INLINE_MAX} and no log_dir was given")
    os.makedirs(log_dir, exist_ok=True)
    ref = os.path.join(log_dir, _sha(data) + ".gz")
    if not os.path.exists(ref):
        tmp = ref + f".tmp{os.getpid()}"
        with gzip.open(tmp, "wb", compresslevel=6) as f:
            f.write(data)
        os.replace(tmp, ref)
    return data[:LOG_HEAD].decode("utf-8", "replace"), True, ref


def read_log(rec: dict, stream: str) -> str:
    """Full text of `stdout` or `stderr` for a record, following log_ref when the inline copy is a head."""
    if not rec.get("log_truncated"):
        return rec[stream]
    # one file per stream: the ref of the longer stream is stored; the other is inline unless also long
    refs = json.loads(rec["log_ref"])
    if stream not in refs:
        return rec[stream]
    with gzip.open(refs[stream], "rb") as f:
        return f.read().decode("utf-8", "replace")


def _base(row_id, dataset_id, pipeline, run_kind, run_index, program, tests, n_cases, n_checks, n_checks_reached,
          mutation, env, verifier):
    if run_kind not in RUN_KINDS:
        raise ValueError(f"run_kind {run_kind!r} not in {RUN_KINDS}")
    if run_kind == "negative_control" and not mutation:
        raise ValueError("negative_control runs must say what was changed (mutation)")
    return {
        "schema_version": SCHEMA_VERSION, "row_id": str(row_id), "dataset_id": dataset_id, "pipeline": pipeline,
        "run_kind": run_kind, "run_index": int(run_index), "program": program,
        "program_sha256": _sha(program.encode("utf-8")), "tests": tests, "n_cases": int(n_cases),
        "n_checks": int(n_checks), "n_checks_reached": None if n_checks_reached is None else int(n_checks_reached),
        "mutation": mutation, "env": asdict(env), "verifier": verifier,
    }


def run_program(*, row_id, dataset_id, pipeline, run_kind, run_index, program, tests, n_cases, n_checks, env,
                command, workdir, filename, timeout_s, verifier, log_dir=None, mutation=None, n_checks_reached=None,
                stdin=None, extra_env=None, judge=default_judge, max_stream=MAX_STREAM):
    """Write `program` to workdir/filename, run `command` and return one lana-verify-v1 record.

    `command` is a list; `{file}` and `{dir}` are replaced by the program path and the run directory.
    `judge(exit_code, stdout, stderr, timed_out) -> (verdict, reason)` decides the verdict (default: exit 0 = pass).
    stdout/stderr are captured to files, so large output does not sit in memory; each stream is capped at
    `max_stream` bytes (RLIMIT_FSIZE) and a run that hits the cap is an `error` with reason `output_limit`.
    """
    rec = _base(row_id, dataset_id, pipeline, run_kind, run_index, program, tests, n_cases, n_checks,
                n_checks_reached, mutation, env, verifier)
    run_dir = os.path.join(workdir, f"r{os.getpid()}_{rec['program_sha256'][:16]}_{run_kind}{run_index}")
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(program)
    cmd = [c.replace("{file}", path).replace("{dir}", run_dir) for c in command]
    out_p, err_p = os.path.join(run_dir, ".stdout"), os.path.join(run_dir, ".stderr")
    proc_env = None if extra_env is None else {**os.environ, **extra_env}

    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE, (max_stream, max_stream))

    timed_out, t0 = False, time.monotonic()
    with open(out_p, "wb") as fo, open(err_p, "wb") as fe:
        try:
            p = subprocess.Popen(cmd, cwd=run_dir, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                 stdout=fo, stderr=fe, env=proc_env, start_new_session=True, preexec_fn=limit)
        except OSError as e:   # interpreter or compiler missing: nothing ran
            _cleanup(run_dir)
            return {**rec, "executed": False, "command": shlex.join(cmd), "exit_code": None, "timed_out": False,
                    "duration_s": 0.0, "stdout": "", "stderr": f"{type(e).__name__}: {e}", "log_truncated": False,
                    "log_ref": None, "verdict": "error", "verdict_reason": "launch_failed", "ts": _now()}
        try:
            p.communicate(input=stdin.encode("utf-8") if stdin is not None else None, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
    dur = time.monotonic() - t0
    with open(out_p, "rb") as f:
        out = f.read()
    with open(err_p, "rb") as f:
        err = f.read()
    verdict, reason = judge(p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), timed_out)
    if len(out) >= max_stream or len(err) >= max_stream:
        verdict, reason = "error", "output_limit"
    so, t1, r1 = _keep_log(out, log_dir)
    se, t2, r2 = _keep_log(err, log_dir)
    refs = {k: r for k, r in (("stdout", r1), ("stderr", r2)) if r}
    _cleanup(run_dir)
    if verdict not in VERDICTS:
        raise ValueError(f"judge returned verdict {verdict!r}")
    return {**rec, "executed": True, "command": shlex.join(cmd), "exit_code": p.returncode, "timed_out": timed_out,
            "duration_s": round(dur, 4), "stdout": so, "stderr": se, "log_truncated": bool(t1 or t2),
            "log_ref": json.dumps(refs) if refs else None, "verdict": verdict, "verdict_reason": reason, "ts": _now()}


def _cleanup(run_dir):
    for name in os.listdir(run_dir):
        p = os.path.join(run_dir, name)
        if os.path.isdir(p) and not os.path.islink(p):   # never follow a link a program has made
            _cleanup(p)
        else:
            os.remove(p)
    os.rmdir(run_dir)


def record_not_executed(*, row_id, dataset_id, pipeline, run_kind, run_index, program, tests, n_cases, n_checks,
                        env, verifier, reason, detail="", mutation=None, verdict="skipped"):
    """A row refused before execution (parse failure, no checks found, unsupported language). Keep it: rejected rows
    need records too."""
    rec = _base(row_id, dataset_id, pipeline, run_kind, run_index, program, tests, n_cases, n_checks, None,
                mutation, env, verifier)
    return {**rec, "executed": False, "command": "", "exit_code": None, "timed_out": False, "duration_s": 0.0,
            "stdout": "", "stderr": detail, "log_truncated": False, "log_ref": None, "verdict": verdict,
            "verdict_reason": reason, "ts": _now()}


def _arrow_schema():
    import pyarrow as pa
    return pa.schema([
        ("schema_version", pa.string()), ("row_id", pa.string()), ("dataset_id", pa.string()),
        ("pipeline", pa.string()), ("run_kind", pa.string()), ("run_index", pa.int32()), ("executed", pa.bool_()),
        ("program", pa.large_string()), ("program_sha256", pa.string()), ("tests", pa.large_string()),
        ("n_cases", pa.int32()), ("n_checks", pa.int32()), ("n_checks_reached", pa.int32()),
        ("mutation", pa.string()),
        ("env", pa.struct([("image", pa.string()), ("image_sha256", pa.string()), ("runtime", pa.string()),
                           ("runtime_version", pa.string()), ("flags", pa.string())])),
        ("command", pa.string()), ("exit_code", pa.int32()), ("timed_out", pa.bool_()),
        ("duration_s", pa.float32()), ("stdout", pa.large_string()), ("stderr", pa.large_string()),
        ("log_truncated", pa.bool_()), ("log_ref", pa.string()), ("verdict", pa.string()),
        ("verdict_reason", pa.string()), ("verifier", pa.string()), ("ts", pa.string()),
    ])


class RecordWriter:
    """Buffers records and writes verify/part_<prefix>_<n>.parquet (zstd). One writer per worker process;
    give each worker its own prefix."""

    def __init__(self, verify_dir: str, prefix: str = "p0", part_rows: int = 20_000):
        self.dir, self.prefix, self.part_rows = verify_dir, prefix, part_rows
        self.buf, self.n = [], len(glob.glob(os.path.join(verify_dir, f"part_{prefix}_*.parquet")))
        os.makedirs(verify_dir, exist_ok=True)

    def add(self, rec: dict):
        missing = set(FIELDS) - set(rec)
        if missing:
            raise ValueError(f"record lacks fields {sorted(missing)}")
        self.buf.append(rec)
        if len(self.buf) >= self.part_rows:
            self.flush()

    def flush(self):
        if not self.buf:
            return
        import pyarrow as pa
        import pyarrow.parquet as pq
        t = pa.Table.from_pylist([{k: r[k] for k in FIELDS} for r in self.buf], schema=_arrow_schema())
        final = os.path.join(self.dir, f"part_{self.prefix}_{self.n:05d}.parquet")
        tmp = final + ".tmp"
        pq.write_table(t, tmp, compression="zstd")
        os.replace(tmp, final)
        self.n += 1
        self.buf = []

    def close(self):
        self.flush()


def load_records(verify_dir: str, columns=None):
    import pyarrow.parquet as pq
    import pyarrow as pa
    parts = sorted(glob.glob(os.path.join(verify_dir, "part_*.parquet")))
    if not parts:
        return pa.Table.from_pylist([], schema=_arrow_schema())
    return pa.concat_tables([pq.read_table(p, columns=columns) for p in parts])


def admit(runs, needs_negative_control: bool, negative_control_rule: str = "all"):
    """Row-level decision from all runs of one row: (admitted, reason).

    negative_control_rule: "all" = every negative control must fail (known-wrong variants); "any" = at least one must
    fail (sampled mutants, some of which can be equivalent to the original program)."""
    if negative_control_rule not in ("all", "any"):
        raise ValueError(negative_control_rule)
    kinds = {}
    for r in runs:
        kinds.setdefault(r["run_kind"], []).append(r)
    if not kinds.get("main"):
        return False, "no_main_run"
    if not kinds.get("repeat"):
        return False, "no_repeat_run"
    for r in kinds["main"] + kinds["repeat"]:
        if r["verdict"] != "pass":
            return False, f"{r['run_kind']}_{r['verdict']}"
        if r["n_checks"] < 1:
            return False, "no_checks"
    if needs_negative_control:
        neg = kinds.get("negative_control", [])
        if not neg:
            return False, "no_negative_control"
        rejected = [r["verdict"] == "fail" for r in neg]
        if not (all(rejected) if negative_control_rule == "all" else any(rejected)):
            return False, "negative_control_not_rejected"
    return True, "admitted"


def finalize(verify_dir: str, dataset_row_ids, *, needs_negative_control: bool, negative_control_rule: str = "all",
             selftest=None, votes_required: int = 2, votes_na_reason: str | None = None, extra=None):
    """Coverage check and row decisions; writes verify_info.json, admitted.parquet and, if coverage holds, .complete.

    A row is admitted only if execution admits it AND its `votes_required` review votes (votes.py) are all PASS. Rows rejected by
    execution need no votes. votes_required=0 is for data without a task statement and needs `votes_na_reason`.

    `dataset_row_ids` are all candidate rows of the dataset, rejected ones included. `selftest` is the result of
    `selftest()` for every runtime used; finalize refuses to mark the directory complete without a passing one.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq
    from .votes import admit_votes, load_votes
    if not votes_required and not votes_na_reason:
        raise ValueError("votes_required=0 needs votes_na_reason (top-level rule: two votes on statement and answer)")
    t = load_records(verify_dir, columns=["row_id", "run_kind", "verdict", "n_checks", "verifier", "env",
                                          "log_truncated", "executed"])
    rows = t.to_pylist()
    by_row = {}
    for r in rows:
        by_row.setdefault(r["row_id"], []).append(r)
    want = {str(x) for x in dataset_row_ids}
    missing = sorted(want - set(by_row))
    decisions = {rid: admit(by_row.get(rid, []), needs_negative_control, negative_control_rule) for rid in sorted(want)}
    executed_ok = {rid for rid, d in decisions.items() if d[0]}
    votes, by_vote = [], {}
    if votes_required:
        votes = load_votes(verify_dir, columns=["row_id", "vote_index", "statement", "answer", "verdict", "judge_model"])
        for v in votes:
            by_vote.setdefault(v["row_id"], []).append(v)
        progs = load_records(verify_dir, columns=["row_id", "run_kind", "program"]).to_pylist()
        main = {r["row_id"]: r["program"] for r in progs if r["run_kind"] == "main"}
        for rid in executed_ok:
            decisions[rid] = admit_votes(by_vote.get(rid, []), main.get(rid, ""), votes_required)
    votes_ok = not any(d[1] == "votes_missing" for d in decisions.values())
    pq.write_table(pa.Table.from_pylist([{"row_id": k, "admitted": v[0], "reason": v[1]}
                                         for k, v in decisions.items()]),
                   os.path.join(verify_dir, "admitted.parquet"), compression="zstd")
    count = lambda key: {k: sum(1 for r in rows if r[key] == k) for k in sorted({r[key] for r in rows})}
    st_ok = bool(selftest) and all(s["ok"] for s in selftest)
    info = {
        "schema_version": SCHEMA_VERSION, "ts": _now(), "n_dataset_rows": len(want), "n_records": len(rows),
        "coverage_ok": not missing, "n_missing": len(missing), "missing_sample": missing[:20],
        "runs_by_kind": count("run_kind"), "verdicts": count("verdict"),
        "n_admitted_by_execution": len(executed_ok), "n_admitted": sum(1 for v in decisions.values() if v[0]),
        "votes_required": votes_required, "votes_na_reason": votes_na_reason, "n_votes": len(votes), "votes_ok": votes_ok,
        "judge_models": sorted({v["judge_model"] for v in votes}),
        "reasons": {k: sum(1 for v in decisions.values() if v[1] == k) for k in sorted({v[1] for v in decisions.values()})},
        "needs_negative_control": needs_negative_control, "negative_control_rule": negative_control_rule,
        "verifiers": sorted({r["verifier"] for r in rows}),
        "envs": sorted({json.dumps(r["env"], sort_keys=True) for r in rows}),
        "n_logs_in_files": sum(1 for r in rows if r["log_truncated"]),
        "verifier_selftest": selftest or [], "selftest_ok": st_ok,
        **(extra or {}),
    }
    with open(os.path.join(verify_dir, "verify_info.json"), "w") as f:
        json.dump(info, f, indent=1)
    done = os.path.join(verify_dir, ".complete")
    if info["coverage_ok"] and st_ok and votes_ok:
        with open(done, "w") as f:
            f.write(info["ts"] + "\n")
    elif os.path.exists(done):
        os.remove(done)
    return info


def stamp(verify_dir: str, verifier: str, verdict: str):
    """Per-row stamp for the dataset row (`stamps` list in lana-doc-v1)."""
    return {"stage": "verify", "tool": verifier, "record": verify_dir, "verdict": verdict, "ts": _now()}

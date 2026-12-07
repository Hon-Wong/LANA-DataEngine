"""Two-vote review of statement and answer (lana-vote-v1; top-level rule in POLICIES.md, 2026-12-07).

A row that passes its own tests can still be wrong: the task text, the solution and the test often come from one generator and
share its mistakes. So two independent teacher votes read the final statement and the final answer, and both must be PASS.
A missing vote, a truncated reply or a reply without a final verdict line counts as FAIL.

    prompt = review_prompt(statement, answer, "Python 3", "python")
    reply = ...                        # two separate samples of the judge; a vote never sees the tests or the other vote
    votes.add(vote_record(row_id=..., vote_index=0, statement=statement, answer=answer, prompt=prompt, reply=reply, ...))

`finalize()` joins the votes with the execution records and admits a row only if both agree.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re

from .records import _now

VOTE_SCHEMA = "lana-vote-v1"
VOTES_REQUIRED = 2
VOTE_FIELDS = ["schema_version", "row_id", "dataset_id", "pipeline", "vote_index", "judge_model", "sampling", "statement",
               "answer", "prompt", "reply", "reasoning", "finish_reason", "verdict", "reason", "judge_code", "ts"]


def review_prompt(statement: str, answer: str, language: str, fence: str = "") -> str:
    return f"""You are the last reviewer of a programming exercise ({language}) before it is printed in a textbook. Look for mistakes; do not assume the author was careful.

Check the statement:
- it is complete and needs nothing that is not there;
- no two rules contradict each other;
- every worked example is right. Compute each one from the rules, not from the solution.

Check the solution:
- it does what the statement says for every input the statement allows, including edge cases and stated limits (depth, size, duplicates, empty input);
- names and parameters match the statement;
- if the answer contains an explanation, everything it claims is true.

Statement:
{statement}

Solution:
```{fence}
{answer}
```

If you find a mistake, or you are not sure, the exercise fails. Style does not matter. End with exactly one line:
VERDICT: PASS
or
VERDICT: FAIL - <the mistake in one sentence>"""


def parse_verdict(reply: str, finish_reason: str = "stop"):
    """('pass' | 'fail', reason). Only a finished reply whose last VERDICT line says PASS is a pass."""
    if finish_reason != "stop":
        return "fail", f"reply not finished ({finish_reason})"
    m = re.findall(r"^\W*VERDICT:\s*(PASS|FAIL)\b[\s\-:*]*(.*)$", reply or "", re.M)
    if not m:
        return "fail", "no verdict line"
    return ("pass", "") if m[-1][0] == "PASS" else ("fail", m[-1][1].strip(" *")[:500] or "no reason given")


def vote_record(*, row_id, dataset_id, pipeline, vote_index, judge_model, sampling, statement, answer, prompt, reply,
                finish_reason, judge_code, reasoning=""):
    verdict, reason = parse_verdict(reply, finish_reason)
    if statement not in prompt or answer not in prompt:
        raise ValueError("the prompt does not contain the statement and the answer this vote is recorded for")
    return {"schema_version": VOTE_SCHEMA, "row_id": str(row_id), "dataset_id": dataset_id, "pipeline": pipeline,
            "vote_index": int(vote_index), "judge_model": judge_model,
            "sampling": sampling if isinstance(sampling, str) else json.dumps(sampling, sort_keys=True), "statement": statement,
            "answer": answer, "prompt": prompt, "reply": reply, "reasoning": reasoning, "finish_reason": finish_reason,
            "verdict": verdict, "reason": reason, "judge_code": judge_code, "ts": _now()}


class VoteWriter:
    """Writes verify/votes_<prefix>_<n>.parquet (zstd). One writer per process, each with its own prefix."""

    def __init__(self, verify_dir: str, prefix: str = "p0", part_rows: int = 20_000):
        self.dir, self.prefix, self.part_rows, self.buf = verify_dir, prefix, part_rows, []
        os.makedirs(verify_dir, exist_ok=True)
        self.n = len(glob.glob(os.path.join(verify_dir, f"votes_{prefix}_*.parquet")))

    def add(self, rec: dict):
        missing = set(VOTE_FIELDS) - set(rec)
        if missing:
            raise ValueError(f"vote lacks fields {sorted(missing)}")
        self.buf.append(rec)
        if len(self.buf) >= self.part_rows:
            self.flush()

    def flush(self):
        if not self.buf:
            return
        import pyarrow as pa
        import pyarrow.parquet as pq
        final = os.path.join(self.dir, f"votes_{self.prefix}_{self.n:05d}.parquet")
        pq.write_table(pa.Table.from_pylist([{k: r[k] for k in VOTE_FIELDS} for r in self.buf]), final + ".tmp", compression="zstd")
        os.replace(final + ".tmp", final)
        self.n, self.buf = self.n + 1, []

    close = flush


def load_votes(verify_dir: str, columns=None) -> list:
    import pyarrow.parquet as pq
    return [r for p in sorted(glob.glob(os.path.join(verify_dir, "votes_*.parquet")))
            for r in pq.read_table(p, columns=columns).to_pylist()]


def admit_votes(votes, program=None, required: int = VOTES_REQUIRED):
    """(admitted, reason) from all votes of one row. `program` is the executed main program: the votes must be about that answer."""
    if len({v["vote_index"] for v in votes}) < required:
        return False, "votes_missing"
    if len({hashlib.sha256((v["statement"] + "\0" + v["answer"]).encode()).hexdigest() for v in votes}) != 1:
        return False, "votes_on_different_texts"
    if program is not None and votes[0]["answer"].strip() not in program:
        return False, "votes_on_another_answer"
    if any(v["verdict"] != "pass" for v in votes):
        return False, "vote_fail"
    return True, "admitted"

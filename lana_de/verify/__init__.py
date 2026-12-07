"""Execution with per-row evidence in the lana-verify-v1 format (docs/schemas/lana-verify-v1.md).

Every execution from 2026-12-06 on goes through this package, so that each row keeps whether it ran, the exact
program and tests, environment, command, exit code, full stdout/stderr and the verdict of every run. From 2026-12-07 on a row
also needs two PASS votes on its statement and answer (votes.py).
"""
from .records import (
    SCHEMA_VERSION, Env, RecordWriter, admit, file_sha256, finalize, load_records, read_log, record_not_executed,
    run_program, stamp, verifier_id,
)
from .selftest import CASES, selftest
from .votes import VOTE_SCHEMA, VoteWriter, admit_votes, load_votes, parse_verdict, review_prompt, vote_record

__all__ = [
    "SCHEMA_VERSION", "Env", "RecordWriter", "admit", "file_sha256", "finalize", "load_records", "read_log",
    "record_not_executed", "run_program", "stamp", "verifier_id", "CASES", "selftest", "VOTE_SCHEMA", "VoteWriter", "admit_votes",
    "load_votes", "parse_verdict", "review_prompt", "vote_record",
]

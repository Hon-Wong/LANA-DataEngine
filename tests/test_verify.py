"""Tests for lana_de.verify (python3 -m unittest discover -s tests). Needs pyarrow; PHP/Java cases run if installed."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lana_de.verify import (Env, RecordWriter, VoteWriter, admit, admit_votes, finalize, load_records, parse_verdict, read_log,  # noqa: E402
                            record_not_executed, review_prompt, run_program, selftest, verifier_id, vote_record)
from lana_de.verify import check  # noqa: E402

PY = Env(image="none", image_sha256=None, runtime="python", runtime_version=sys.version.split()[0], flags="(no -O)")
VER = verifier_id(__file__)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="lana_verify_test_")
        self.work = os.path.join(self.d, "work")
        os.makedirs(self.work)

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_py(self, src, run_kind="main", idx=0, row="r1", mutation=None, **kw):
        return run_program(row_id=row, dataset_id="t", pipeline="code.synth.test", run_kind=run_kind, run_index=idx,
                           program=src, tests=src, n_cases=1, n_checks=1, env=PY,
                           command=[sys.executable, "{file}"], workdir=self.work, filename="p.py",
                           timeout_s=kw.pop("timeout_s", 20), verifier=VER, mutation=mutation,
                           log_dir=os.path.join(self.d, "verify", "logs"), **kw)


    def vote(self, row, k, answer, reply="checked\nVERDICT: PASS", statement="Add one and one.", finish="stop"):
        return vote_record(row_id=row, dataset_id="t", pipeline="code.synth.test", vote_index=k, judge_model="j", sampling={"temperature": 0.6},
                           statement=statement, answer=answer, prompt=review_prompt(statement, answer, "Python 3", "python"), reply=reply,
                           finish_reason=finish, judge_code="x@1")


class TestRun(Base):
    def test_pass_fail(self):
        ok = self.run_py("print('hi')\nassert 1 + 1 == 2\n")
        self.assertEqual((ok["verdict"], ok["exit_code"], ok["stdout"], ok["executed"]), ("pass", 0, "hi\n", True))
        bad = self.run_py("assert 1 + 1 == 3\n")
        self.assertEqual(bad["verdict"], "fail")
        self.assertIn("AssertionError", bad["stderr"])
        self.assertEqual(os.listdir(self.work), [])   # run files are removed

    def test_timeout(self):
        r = self.run_py("import time\ntime.sleep(30)\n", timeout_s=1)
        self.assertEqual((r["verdict"], r["timed_out"]), ("timeout", True))
        self.assertLess(r["duration_s"], 10)

    def test_long_log_kept_whole(self):
        r = self.run_py("import sys\nsys.stdout.write('x' * (3 << 20))\n")
        self.assertTrue(r["log_truncated"])
        self.assertEqual(len(r["stdout"]), 64 << 10)
        self.assertEqual(len(read_log(r, "stdout")), 3 << 20)
        self.assertEqual(read_log(r, "stderr"), "")

    def test_output_limit(self):
        r = self.run_py("import sys\nsys.stdout.write('x' * (2 << 20))\n", max_stream=1 << 20)
        self.assertEqual((r["verdict"], r["verdict_reason"]), ("error", "output_limit"))

    def test_launch_failure(self):
        r = run_program(row_id="r", dataset_id="t", pipeline="p", run_kind="main", run_index=0, program="x",
                        tests="", n_cases=1, n_checks=1, env=PY, command=["/nonexistent/interp", "{file}"],
                        workdir=self.work, filename="p", timeout_s=5, verifier=VER)
        self.assertEqual((r["executed"], r["verdict"], r["verdict_reason"]), (False, "error", "launch_failed"))

    def test_negative_control_needs_mutation(self):
        with self.assertRaises(ValueError):
            self.run_py("pass\n", run_kind="negative_control")


class TestSelftest(Base):
    def test_python_ok_and_O_caught(self):
        st = selftest("python", command=[sys.executable, "{file}"], env=PY, workdir=self.work, verifier=VER)
        self.assertTrue(st["ok"])
        bad = selftest("python", command=[sys.executable, "-O", "{file}"], env=PY, workdir=self.work, verifier=VER)
        self.assertFalse(bad["ok"])                      # -O strips asserts: the known-wrong answer passes
        self.assertEqual(bad["known_wrong"]["verdict"], "pass")

    @unittest.skipUnless(shutil.which("php"), "php not installed")
    def test_php_disabled_asserts_caught(self):
        env = Env("none", None, "php", "?", "")
        on = selftest("php", command=["php", "-d", "zend.assertions=1", "-d", "assert.exception=1", "{file}"],
                      env=env, workdir=self.work, verifier=VER)
        self.assertTrue(on["ok"])
        off = selftest("php", command=["php", "-d", "zend.assertions=-1", "{file}"], env=env, workdir=self.work,
                       verifier=VER)
        self.assertFalse(off["ok"])


class TestFinalize(Base):
    def test_admission_coverage_and_check(self):
        vd = os.path.join(self.d, "verify")
        w = RecordWriter(vd, prefix="w0", part_rows=2)
        good, bad = "assert 1 + 1 == 2\n", "assert 1 + 1 == 3\n"
        for i, kind in enumerate(["main", "repeat"]):
            w.add(self.run_py(good, kind, i, row="a"))
        w.add(self.run_py(bad, "negative_control", 2, row="a", mutation="2 -> 3"))
        w.add(self.run_py(good, "main", 0, row="b"))
        w.add(self.run_py(bad, "repeat", 1, row="b"))
        w.add(record_not_executed(row_id="c", dataset_id="t", pipeline="p", run_kind="main", run_index=0,
                                  program="def f(): pass", tests="", n_cases=0, n_checks=0, env=PY, verifier=VER,
                                  reason="no_checks"))
        w.close()
        vw = VoteWriter(vd)
        for k in (0, 1):
            vw.add(self.vote("a", k, good))
        vw.close()
        self.assertEqual(len(load_records(vd)), 6)
        st = [selftest("python", command=[sys.executable, "{file}"], env=PY, workdir=self.work, verifier=VER)]

        info = finalize(vd, ["a", "b", "c", "d"], needs_negative_control=True, selftest=st)
        self.assertFalse(info["coverage_ok"])            # d has no record
        self.assertFalse(os.path.exists(os.path.join(vd, ".complete")))
        self.assertNotEqual(check.main([vd]), 0)

        info = finalize(vd, ["a", "b", "c"], needs_negative_control=True, selftest=st)
        self.assertTrue(info["coverage_ok"] and info["selftest_ok"])
        self.assertEqual(info["n_admitted"], 1)
        self.assertEqual(info["reasons"], {"admitted": 1, "no_repeat_run": 1, "repeat_fail": 1})
        self.assertTrue(os.path.exists(os.path.join(vd, ".complete")))
        self.assertEqual(check.main([vd]), 0)
        with open(os.path.join(vd, "verify_info.json")) as f:
            json.load(f)

        info = finalize(vd, ["a", "b", "c"], needs_negative_control=True, selftest=None)
        self.assertFalse(os.path.exists(os.path.join(vd, ".complete")))   # no verifier self-test, not complete

    def test_votes_are_enforced(self):
        good, st = "assert 1 + 1 == 2\n", [selftest("python", command=[sys.executable, "{file}"], env=PY, workdir=self.work, verifier=VER)]

        def build(name, votes):
            vd = os.path.join(self.d, name)
            w = RecordWriter(vd); v = VoteWriter(vd)
            for i, kind in enumerate(["main", "repeat"]):
                w.add(self.run_py(good, kind, i, row="a"))
            for x in votes:
                v.add(x)
            w.close(); v.close()
            return vd, finalize(vd, ["a"], needs_negative_control=False, selftest=st)

        vd, info = build("two_pass", [self.vote("a", 0, good), self.vote("a", 1, good)])
        self.assertEqual((info["reasons"], check.main([vd])), ({"admitted": 1}, 0))
        vd, info = build("one_fail", [self.vote("a", 0, good), self.vote("a", 1, good, "VERDICT: FAIL - wrong example")])
        self.assertEqual((info["reasons"], info["n_admitted_by_execution"], check.main([vd])), ({"vote_fail": 1}, 1, 0))
        for name, votes in (("no_votes", []), ("one_vote", [self.vote("a", 0, good)]), ("same_vote_twice", [self.vote("a", 0, good)] * 2)):
            vd, info = build(name, votes)
            self.assertEqual((info["reasons"], info["n_admitted"]), ({"votes_missing": 1}, 0))
            self.assertFalse(os.path.exists(os.path.join(vd, ".complete")))
            self.assertNotEqual(check.main([vd]), 0)
        vd, info = build("other_answer", [self.vote("a", k, "assert True is True\n") for k in (0, 1)])
        self.assertEqual(info["reasons"], {"votes_on_another_answer": 1})
        with self.assertRaises(ValueError):
            finalize(vd, ["a"], needs_negative_control=False, selftest=st, votes_required=0)
        info = finalize(vd, ["a"], needs_negative_control=False, selftest=st, votes_required=0, votes_na_reason="no task statement")
        self.assertEqual(info["n_admitted"], 1)

    def test_verdict_parsing(self):
        self.assertEqual(parse_verdict("text\n**VERDICT: PASS**")[0], "pass")
        self.assertEqual(parse_verdict("VERDICT: PASS\nwait\nVERDICT: FAIL - example 2 is wrong"), ("fail", "example 2 is wrong"))
        self.assertEqual(parse_verdict("looks fine")[0], "fail")
        self.assertEqual(parse_verdict("VERDICT: PASS", "length")[0], "fail")
        a, b = self.vote("a", 0, "x = 1"), self.vote("a", 1, "x = 1", statement="Another task.")
        self.assertEqual(admit_votes([a, b]), (False, "votes_on_different_texts"))

    def test_admit_rules(self):
        p = lambda k, v, n=1: {"run_kind": k, "verdict": v, "n_checks": n}
        self.assertEqual(admit([p("main", "pass"), p("repeat", "pass")], False), (True, "admitted"))
        self.assertEqual(admit([p("main", "pass"), p("repeat", "pass")], True), (False, "no_negative_control"))
        self.assertEqual(admit([p("main", "pass"), p("repeat", "pass"), p("negative_control", "pass")], True),
                         (False, "negative_control_not_rejected"))
        self.assertEqual(admit([p("main", "pass", 0), p("repeat", "pass", 0)], False), (False, "no_checks"))
        mixed = [p("main", "pass"), p("repeat", "pass"), p("negative_control", "pass"), p("negative_control", "fail")]
        self.assertEqual(admit(mixed, True), (False, "negative_control_not_rejected"))
        self.assertEqual(admit(mixed, True, "any"), (True, "admitted"))
        self.assertEqual(admit(mixed[:3], True, "any"), (False, "negative_control_not_rejected"))


class CleanupTest(Base):
    def test_cleanup_does_not_follow_links(self):
        keep = os.path.join(self.d, "keep")
        os.makedirs(keep)
        with open(os.path.join(keep, "data.txt"), "w") as f:
            f.write("x")
        r = self.run_py(f"import os\nos.symlink({keep!r}, 'link')\nos.makedirs('sub/deeper')\n")
        self.assertEqual(r["verdict"], "pass")
        self.assertTrue(os.path.exists(os.path.join(keep, "data.txt")))
        self.assertEqual(os.listdir(self.work), [])


if __name__ == "__main__":
    unittest.main()

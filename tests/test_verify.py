"""Tests for lana_de.verify (python3 -m unittest discover -s tests). Needs pyarrow; PHP/Java cases run if installed."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lana_de.verify import (Env, RecordWriter, admit, finalize, load_records, read_log, record_not_executed,  # noqa: E402
                            run_program, selftest, verifier_id)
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


if __name__ == "__main__":
    unittest.main()

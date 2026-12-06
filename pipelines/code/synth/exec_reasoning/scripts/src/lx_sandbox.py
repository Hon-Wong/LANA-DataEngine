"""Sandboxed executor for LANA-code execution-reasoning data (Claude claude_lx_, 2026-11-14).

Runs as a SEPARATE process (never imported by the driver). Protocol: one JSON task per stdin line, one JSON result
per stdout line. Each task = one function (normalized code defining `f`) + a list of literal input strings.
Every task runs in a fresh fork()ed child with resource limits:
  RLIMIT_AS 1.5 GB, RLIMIT_CPU ~ (0.3 s per input + 2 s), RLIMIT_FSIZE 0 (no file writes), RLIMIT_CORE 0,
  wall clock 0.3 s per input (setitimer; at most 2 timeouts per task) + parent SIGKILL deadline.
Snippet code sees restricted builtins (no open/exec/eval/compile/input/print/globals/locals/vars/id/hash/
breakpoint/exit/quit/help/memoryview) and an __import__ that only returns pre-imported whitelisted stdlib modules.
The launcher runs this file under `unshare -rn` (no network namespace) when the node allows it, with cwd inside
/dev/shm/<tag>$SLURM_JOB_ID. Each input is executed with a freshly exec'd function (no state carried between
inputs). Optional tracing records line events of the top-level f frame with per-line local-variable diffs.
"""
import ast
import builtins
import json
import os
import resource
import select
import signal
import sys
import time

# Pre-import whitelisted pure stdlib modules so snippets never touch the filesystem for imports.
import array, bisect, cmath, collections, copy, decimal, fractions, functools, heapq, itertools, keyword  # noqa
import math, numbers, operator, re, statistics, string, textwrap, typing, unicodedata, json as _json  # noqa
import collections.abc  # noqa

WHITELIST = {"array", "bisect", "cmath", "collections", "copy", "decimal", "fractions", "functools", "heapq",
             "itertools", "keyword", "math", "numbers", "operator", "re", "statistics", "string", "textwrap",
             "typing", "unicodedata", "json"}
BANNED_BUILTINS = {"open", "exec", "eval", "compile", "input", "print", "globals", "locals", "vars", "id", "hash",
                   "breakpoint", "exit", "quit", "help", "memoryview", "__import__", "copyright", "credits",
                   "license"}

PER_INPUT_S = 0.3   # wall limit per input (CRUX-style functions run in microseconds)
MAX_TIMEOUTS = 2   # after this many timeouts in one task the remaining inputs are skipped
MAX_EVENTS = 150
MAX_REPR = 200      # output repr cap returned to the driver (driver applies the 200-char rule)
MAX_VAR_REPR = 200  # trace snapshot repr cap (== output cap so the return value is always displayable)


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name.split(".")[0] not in WHITELIST:
        raise ImportError("blocked import: %s" % name)
    mod = sys.modules.get(name)
    if mod is None:
        raise ImportError("not preloaded: %s" % name)
    if fromlist:
        return mod
    return sys.modules[name.split(".")[0]]


SAFE_BUILTINS = {k: v for k, v in vars(builtins).items() if k not in BANNED_BUILTINS}
SAFE_BUILTINS["__import__"] = _guarded_import


class _Timeout(BaseException):
    pass


def _alarm(signum, frame):
    raise _Timeout()


def _crepr(v):
    """repr, with set elements sorted when possible (set display order depends on the hash seed)."""
    if isinstance(v, set) and v:
        try:
            return "{" + ", ".join(repr(x) for x in sorted(v)) + "}"
        except Exception:
            return repr(v)
    return repr(v)


def _literal_ok(v, rep):
    try:
        back = ast.literal_eval(rep)
    except Exception:
        return False
    try:
        if isinstance(v, set):
            return back == v and type(back) is set
        return repr(back) == rep and back == v
    except Exception:
        return False


def _var_view(v):
    """(repr or None, type name, len or -1) for a trace snapshot; None repr = not displayable."""
    if callable(v) or isinstance(v, type(sys)) or isinstance(v, type):
        return None
    try:
        r = _crepr(v)
    except Exception:
        return None
    if " at 0x" in r or " object at " in r:
        return None
    try:
        n = len(v)
    except Exception:
        n = -1
    tn = type(v).__name__
    if len(r) > MAX_VAR_REPR:
        return [None, tn, n]
    return [r, tn, n]


def _run_one(code_obj, inp, do_trace):
    ns = {"__builtins__": SAFE_BUILTINS, "__name__": "__lx__"}
    events = []
    st = {"depth": 0, "recursive": False, "overflow": False, "prev": None}
    target = None

    def local_tracer(frame, event, arg):
        if st["overflow"] or st["recursive"]:
            return None
        if frame.f_code is not target:
            return None
        if event in ("line", "return"):
            cur = {}
            for k, v in frame.f_locals.items():
                if k.startswith("__"):
                    continue
                vv = _var_view(v)
                if vv is not None:
                    cur[k] = vv
            prev = st["prev"] or {}
            diff = {k: v for k, v in cur.items() if prev.get(k) != v}
            gone = [k for k in prev if k not in cur]
            st["prev"] = cur
            if event == "line":
                events.append(["line", frame.f_lineno, diff, gone])
            else:
                rv = _var_view(arg)
                events.append(["return", frame.f_lineno, diff, gone, rv])
                st["depth"] -= 1
            if len(events) > MAX_EVENTS:
                st["overflow"] = True
                return None
        elif event == "exception" and events and events[-1][0] == "line" and len(events[-1]) == 4 \
                and events[-1][1] == frame.f_lineno:
            events[-1].append(getattr(arg[0], "__name__", "Exception"))  # this line raised (maybe caught later)
        return local_tracer

    def global_tracer(frame, event, arg):
        if event == "call" and frame.f_code is target:
            if st["depth"] >= 1:
                st["recursive"] = True
                return None
            st["depth"] += 1
            return local_tracer
        return None

    signal.setitimer(signal.ITIMER_REAL, PER_INPUT_S)
    t0 = time.perf_counter()
    try:
        exec(code_obj, ns)
        fn = ns.get("f")
        if fn is None or not callable(fn):
            return {"ok": False, "err": "no_f"}
        target = getattr(fn, "__code__", None)
        call = compile("f(%s)" % inp, "<call>", "eval")
        if do_trace and target is not None:
            sys.settrace(global_tracer)
            try:
                res = eval(call, ns)
            finally:
                sys.settrace(None)
        else:
            res = eval(call, ns)
        dt = time.perf_counter() - t0
        signal.setitimer(signal.ITIMER_REAL, 0)
    except _Timeout:
        sys.settrace(None)
        return {"ok": False, "err": "timeout"}
    except RecursionError:
        sys.settrace(None)
        signal.setitimer(signal.ITIMER_REAL, 0)
        return {"ok": False, "err": "RecursionError"}
    except BaseException as e:  # noqa
        sys.settrace(None)
        signal.setitimer(signal.ITIMER_REAL, 0)
        return {"ok": False, "err": type(e).__name__}
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    try:
        rep = _crepr(res)
    except BaseException:
        return {"ok": False, "err": "repr"}
    if len(rep) > MAX_REPR:
        return {"ok": False, "err": "long_output", "len": len(rep)}
    if not _literal_ok(res, rep):
        return {"ok": False, "err": "non_literal"}
    out = {"ok": True, "out": rep, "us": int(dt * 1e6)}
    if do_trace:
        if st["recursive"]:
            out["trace_err"] = "recursive"
        elif st["overflow"]:
            out["trace_err"] = "overflow"
        else:
            out["trace"] = events
    return out


def _child(task):
    n = max(1, len(task.get("inputs") or task.get("checks") or []))
    resource.setrlimit(resource.RLIMIT_AS, (1536 << 20, 1536 << 20))
    cpu = int(PER_INPUT_S * n + 2)  # whole seconds; the setitimer wall limit is the binding one
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.setrecursionlimit(1000)
    signal.signal(signal.SIGALRM, _alarm)
    try:
        code_obj = compile(task["code"], "<lx>", "exec")
    except BaseException as e:  # noqa
        return {"fatal": "compile:" + type(e).__name__}
    if "checks" in task:  # verification mode: exec the code, then each assertion statement, in a fresh namespace
        res = []
        for chk in task["checks"]:
            ns = {"__builtins__": SAFE_BUILTINS, "__name__": "__lx__"}
            signal.setitimer(signal.ITIMER_REAL, PER_INPUT_S)
            try:
                exec(code_obj, ns)
                exec(compile(chk, "<check>", "exec"), ns)
                res.append({"ok": True})
            except _Timeout:
                res.append({"ok": False, "err": "timeout"})
            except BaseException as e:  # noqa
                res.append({"ok": False, "err": type(e).__name__})
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        return {"res": res}
    trace = task.get("trace", True)
    res = []
    n_to = 0
    for inp in task["inputs"]:
        if n_to >= MAX_TIMEOUTS:
            res.append({"ok": False, "err": "skipped_after_timeouts"})
            continue
        r = _run_one(code_obj, inp, trace)
        n_to += r.get("err") == "timeout"
        res.append(r)
    return {"res": res}


def run_task(task):
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:  # child
        os.close(r)
        try:
            out = _child(task)
            data = json.dumps(out).encode()
        except BaseException as e:  # noqa
            data = json.dumps({"fatal": "child:" + type(e).__name__}).encode()
        try:
            view = memoryview(data)
            while view:
                k = os.write(w, view)
                view = view[k:]
        except BaseException:
            pass
        os._exit(0)
    os.close(w)
    n = max(1, len(task.get("inputs") or task.get("checks") or []))
    deadline = time.monotonic() + PER_INPUT_S * n + 1.5
    chunks = []
    killed = False
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            killed = True
            break
        rl, _, _ = select.select([r], [], [], left)
        if rl:
            b = os.read(r, 1 << 20)
            if not b:
                break
            chunks.append(b)
    os.close(r)
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    if killed:
        return {"fatal": "killed_deadline"}
    try:
        return json.loads(b"".join(chunks).decode())
    except Exception:
        return {"fatal": "bad_child_output"}


def main():
    # The worker itself also carries limits (no file writes from snippets; it only writes to stdout pipe).
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        task = json.loads(line)
        res = run_task(task)
        res["id"] = task.get("id")
        out.write(json.dumps(res) + "\n")
        out.flush()


if __name__ == "__main__":
    main()

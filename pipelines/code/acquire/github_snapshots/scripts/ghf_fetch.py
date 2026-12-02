"""Fresh-GitHub fetch + file filter (Claude codedl8k, 2026-11-02). Runs in ONE serial-partition job at a time (one IP).

For each discovered repo of the given tier (order: as discovered): codeload tarball of HEAD streamed by curl into memory
(nothing written to disk), files filtered by the pilot rules (rawcode: UTF-8, no NUL, not blank, 0 < bytes <= 100,000,
PATH_RE lock/minified/map/generated; vendor directories; binary extensions), L2 key computed. Eligible files are written
as raw candidate batches S/ghf/raw/<tier>/b<job>_<n>.parquet (zstd; text, repo, rel_path, language, license, stars,
created_at, pushed_at, key_hi, key_lo, nbytes). A repo is logged done only after its batch is written; reruns resume.
Politeness: 4 downloads at once, >= 0.5 s between starts. HTTP 429/403: global pause with exponential back-off
(60 s doubling, <= 30 min); 8 consecutive throttled replies -> STOP file, exit 3. 404/451: skipped and logged.
usage: ghf_fetch.py TIER [--deadline-min M] [--max-tar-mb 300] [--batch-mb 400] [--big-pass]
Patch 2026-11-03 (coordinator diagnosis of jobs 63287619 / 63309355; original kept as ghf_fetch.py.orig_20261103):
  - tarballs are streamed from curl and aborted at --max-tar-mb (300 MB; codeload tarballs have no Content-Length, so
    curl --max-filesize alone cannot enforce it); repos over the cap, or with > --max-repo-text-mb (400 MB) of eligible
    text, are written to skipped_big.jsonl (with size_kb) instead of failing; --big-pass later fetches exactly those
    with one worker, a 2 GB cap and a small batch threshold
  - watchdog: a result not ready 20 min after submission is dropped as lost_timeout (not logged done, so the next job
    retries it) and its slot is refilled (OOM-killed workers never return a result)
  - batches flush at <= --batch-mb (400 MB) of text; workers drop the tar bytes before returning (rows + counts only)
  - peak RSS (parent and workers) is logged every 10 min and at the end
"""
import argparse, collections, io, json, multiprocessing as mp, os, re, resource, subprocess, sys, tarfile, time, urllib.parse
from pathlib import Path


def _no_thp():
    """2026-11-16: no transparent huge pages for this process and its children (prctl PR_SET_THP_DISABLE = 41); on the
    long-running login nodes THP=always made allocations spend most of their time in the kernel (merge 493 s -> 26 s)."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(41, 1, 0, 0, 0)
    except Exception:
        pass


_no_thp()

CM = Path("/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/claude_mathcode_20261029")
S = Path(os.environ.get("GHF_S", "/leonardo_scratch/large/userexternal/hwang004/claude_codedl_20261031/ghf"))
sys.path.insert(0, str(CM / "code_xdedup/scripts"))
sys.path.insert(0, str(CM / "codedl8k/scripts"))
import xd_common as X  # noqa: E402
import gh_pilot as GP  # noqa: E402  (PATH_RE, VENDOR_RE, BIN_EXT, BYTE_CAP: identical rules to the pilot)

BATCH_REPOS = 2000
GAP = float(os.environ.get("GHF_GAP", "0.5"))  # 2026-11-16 code-data session: start spacing, s (was fixed 0.5)
WATCHDOG_S = 20 * 60


def rss_mb(pid="self"):
    try:
        for l in open(f"/proc/{pid}/status"):
            if l.startswith("VmRSS:"):
                return int(l.split()[1]) // 1024
    except Exception:
        return 0
    return 0


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


_SH = {}


def _init(lock, last, pause, max_tar, max_text):
    _SH.update(lock=lock, last=last, pause=pause, max_tar=max_tar, max_text=max_text)
    X.arrow_single() if hasattr(X, "arrow_single") else None


def work(job):
    full, meta = job
    # polite start spacing and global pause, shared across workers
    while True:
        with _SH["lock"]:
            t = time.time()
            if t >= _SH["pause"].value and t - _SH["last"].value >= GAP:
                _SH["last"].value = t
                break
        time.sleep(0.2)
    t0 = time.time()
    url = "https://codeload.github.com/" + urllib.parse.quote(full, safe="/") + "/tar.gz/HEAD"
    cap = _SH["max_tar"]
    p = subprocess.Popen(["curl", "-sS", "-L", "--fail", "--connect-timeout", "20", "--max-time", "1080", "--max-filesize", str(cap),
                          "-A", "codedl8k-fresh-code", url], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    buf = bytearray()
    over = False
    while True:
        chunk = p.stdout.read(1 << 20)
        if not chunk:
            break
        buf += chunk
        if len(buf) > cap:
            over = True
            p.kill()
            break
    p.stdout.close()
    err = p.stderr.read().decode(errors="replace")[-200:]
    rc = p.wait()
    dl_sec = time.time() - t0
    if over or rc == 63:  # 63 = curl "maximum file size exceeded"
        n = len(buf); del buf
        return dict(repo=full, ok=False, skipped_big=True, reason="tar_over_cap", seen_bytes=n, size_kb=meta.get("size_kb"), sec=round(dl_sec, 1))
    if rc != 0:
        del buf
        code = re.search(r"error: (\d{3})", err)
        return dict(repo=full, ok=False, rc=rc, http=int(code.group(1)) if code else None, err=err, sec=round(dl_sec, 1))
    data = bytes(buf); del buf
    cnt = collections.Counter()
    rows = []
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                rel = m.name.split("/", 1)[1] if "/" in m.name else m.name
                cnt["files"] += 1; cnt["bytes_all"] += m.size
                ext = rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
                if GP.VENDOR_RE.search("/" + rel):
                    cnt["vendor"] += 1; continue
                if GP.PATH_RE.search("/" + rel.lower()):
                    cnt["path_rule"] += 1; continue
                if ext in GP.BIN_EXT:
                    cnt["binary_ext"] += 1; continue
                if m.size == 0:
                    cnt["empty"] += 1; continue
                if m.size > GP.BYTE_CAP:
                    cnt["over_100kB"] += 1; continue
                b = tf.extractfile(m).read()
                if b"\x00" in b:
                    cnt["nul"] += 1; continue
                try:
                    s = b.decode("utf-8")
                except UnicodeDecodeError:
                    cnt["bad_utf8"] += 1; continue
                if not s.strip():
                    cnt["blank"] += 1; continue
                dg = X.key_bytes(b)
                hi, lo = int.from_bytes(dg[:8], "big"), int.from_bytes(dg[8:16], "big")
                rows.append((s, rel, X.CANON[X.canon_id(rel)], hi, lo, len(b)))
                cnt["eligible"] += 1; cnt["eligible_bytes"] += len(b)
                if cnt["eligible_bytes"] > _SH["max_text"]:
                    break
    except Exception as e:
        n = len(data); del data
        return dict(repo=full, ok=False, rc=-1, http=None, err="tar: " + repr(e)[:150], sec=round(dl_sec, 1), tar_bytes=n)
    n = len(data); del data  # tar bytes are not returned to the parent
    if cnt["eligible_bytes"] > _SH["max_text"]:
        del rows
        return dict(repo=full, ok=False, skipped_big=True, reason="text_over_cap", tar_bytes=n, size_kb=meta.get("size_kb"), sec=round(dl_sec, 1))
    return dict(repo=full, ok=True, tar_bytes=n, sec=round(dl_sec, 1), parse_sec=round(time.time() - t0 - dl_sec, 2),
                counts=dict(cnt), rows=rows, meta=meta)


def write_batch(tier, job, n, recs):
    import pyarrow as pa, pyarrow.parquet as pq
    out = S / "raw" / tier / f"b{job}_{n:04d}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = collections.defaultdict(list)
    # Claude 2026-11-08: tar member names can carry surrogate-escaped non-UTF-8 bytes; pyarrow rejects them (446 failed rounds).
    _u = lambda x: x.encode("utf-8", "surrogateescape").decode("utf-8", "replace") if isinstance(x, str) else x
    for r in recs:
        m = r["meta"]
        for s, rel, lang, hi, lo, nb in r["rows"]:
            cols["text"].append(_u(s)); cols["repo"].append(_u(r["repo"])); cols["rel_path"].append(_u(rel)); cols["language"].append(_u(lang))
            cols["license"].append(_u(m.get("license"))); cols["stars"].append(m.get("stars")); cols["created_at"].append(m.get("created_at"))
            cols["pushed_at"].append(m.get("pushed_at")); cols["key_hi"].append(hi); cols["key_lo"].append(lo); cols["nbytes"].append(nb)
    schema = pa.schema([("text", pa.large_string()), ("repo", pa.string()), ("rel_path", pa.string()), ("language", pa.string()),
                        ("license", pa.string()), ("stars", pa.int64()), ("created_at", pa.string()), ("pushed_at", pa.string()),
                        ("key_hi", pa.uint64()), ("key_lo", pa.uint64()), ("nbytes", pa.int64())])
    t = pa.Table.from_pydict(dict(cols), schema=schema) if cols else schema.empty_table()
    tmp = out.with_name("." + out.name + ".tmp")
    pq.write_table(t, tmp, compression="zstd", row_group_size=1024)
    os.replace(tmp, out)
    return str(out), t.num_rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tier")
    ap.add_argument("--deadline-min", type=float, default=225)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-tar-mb", type=float, default=300)
    ap.add_argument("--max-repo-text-mb", type=float, default=400)
    ap.add_argument("--batch-mb", type=float, default=400)
    ap.add_argument("--big-pass", action="store_true", help="fetch the repos listed in skipped_big.jsonl (use --workers 1)")
    a = ap.parse_args()
    if a.big_pass:
        a.max_tar_mb, a.max_repo_text_mb = max(a.max_tar_mb, 2048), max(a.max_repo_text_mb, 1e9)
    elif a.tier.startswith("z"):
        # 2026-11-19: zero-star active tiers (z100*) hold auto-generated data/log repos; with the 300/400 MB caps the
        # serial job (30 GB) was OOM-killed in its first round. Repos over these caps are logged as skipped_big.
        a.max_tar_mb, a.max_repo_text_mb, a.batch_mb = min(a.max_tar_mb, 100), min(a.max_repo_text_mb, 100), min(a.batch_mb, 200)
    BATCH_BYTES = int(a.batch_mb * 1e6)
    t_start = time.time()
    job = os.environ.get("SLURM_JOB_ID") or os.environ.get("GHF_JOB", "x")  # GHF_JOB: login-node runners (2026-11-16)
    fd = S / "fetch" / a.tier
    fd.mkdir(parents=True, exist_ok=True)
    if (S / "fetch" / "STOP").exists():
        raise SystemExit("STOP file present")
    if "GHF_S" not in os.environ and not (S / "fetch" / "PATCH_VERIFIED_20261103").exists():
        # gate (2026-11-03): production fetch waits for the 50-repo verification of this patch (ghf_fetch_check.py)
        t_gate = time.time()
        while not (S / "fetch" / "PATCH_VERIFIED_20261103").exists() and time.time() - t_gate < 1800:
            time.sleep(60)
        if not (S / "fetch" / "PATCH_VERIFIED_20261103").exists():
            raise SystemExit(4)
    repos = [json.loads(l) for l in open(S / "discover" / a.tier / "repos.jsonl")]
    done = set()
    if (fd / "done.jsonl").exists():
        done = {json.loads(l)["repo"] for l in open(fd / "done.jsonl")}
    big = {}
    if (fd / "skipped_big.jsonl").exists():
        for l in open(fd / "skipped_big.jsonl"):
            x = json.loads(l); big[x["repo"]] = x
    if not a.big_pass and (fd / "events.jsonl").exists():
        # 2026-11-18: codeload answers 429 every time for giant archives (e.g. a Chromium fork in c2 refused 6 rounds in a
        # row); such a repo was neither ok nor fail, so the tier never wrote complete.json and the serial chain looped.
        # Three or more 429/403 replies in separate attempts -> treat it like a skipped big repo (shallow-clone route).
        thr = collections.Counter()
        for l in open(fd / "events.jsonl"):
            if '"throttled"' not in l:
                continue
            try:
                x = json.loads(l)
            except ValueError:
                continue
            if x.get("event") == "throttled" and x.get("repo"):
                thr[x["repo"]] += 1
        with open(fd / "skipped_big.jsonl", "a") as fb:
            for rname, c in thr.items():
                if c >= 3 and rname not in big and rname not in done:
                    big[rname] = dict(t=now(), job=job, repo=rname, skipped_big=True, reason="codeload_429_x%d" % c)
                    fb.write(json.dumps(big[rname]) + "\n")
    if a.big_pass:
        sel = [r for r in repos if r["full_name"] in big and r["full_name"] not in done]
    else:
        sel = [r for r in repos if r["full_name"] not in done and r["full_name"] not in big]
    todo = [(r["full_name"], dict(license=r.get("license"), stars=r.get("stars"), created_at=r.get("created_at"), pushed_at=r.get("pushed_at"),
                                  size_kb=r.get("size_kb"))) for r in sel]
    fbig = open(fd / "skipped_big.jsonl", "a")
    lock = mp.Lock(); last = mp.Value("d", 0.0); pause = mp.Value("d", 0.0)
    flog = open(fd / "done.jsonl", "a"); ev = open(fd / "events.jsonl", "a")
    ev.write(json.dumps(dict(t=now(), event="start", job=job, host=os.uname().nodename, todo=len(todo), done_before=len(done))) + "\n"); ev.flush()
    batch, bbytes, nb_idx = [], 0, 0
    pend = []
    throttled, back = 0, 60
    tot = collections.Counter()
    stop = 0

    def flush():
        nonlocal batch, bbytes, nb_idx
        if not batch:
            return
        path, rows = write_batch(a.tier, job, nb_idx, [r for r in batch if r["ok"]])
        for r in batch:
            flog.write(json.dumps({k: v for k, v in r.items() if k not in ("rows", "meta")} | dict(batch=path if r["ok"] else None)) + "\n")
        flog.flush()
        nb_idx += 1; batch, bbytes = [], 0
        tot["batches"] += 1

    rss = dict(parent=0, workers=0)
    last_rss = 0
    with mp.get_context("fork").Pool(a.workers, initializer=_init, initargs=(lock, last, pause, int(a.max_tar_mb * 1e6), int(a.max_repo_text_mb * 1e6)),
                                     maxtasksperchild=int(os.environ.get("GHF_MAXTASKS", "200"))) as pool:
        it = iter(todo)
        inflight = []
        while True:
            late = time.time() - t_start > a.deadline_min * 60 or stop
            while not late and len(inflight) < a.workers * 2:
                try:
                    j = next(it)
                except StopIteration:
                    break
                inflight.append((pool.apply_async(work, (j,)), time.time(), j[0]))
            if not inflight:
                break
            still = []
            for f, ts, rname in inflight:
                if not f.ready():
                    if time.time() - ts > WATCHDOG_S:  # worker OOM-killed or hung: drop, retried by the next job
                        tot["lost_timeout"] += 1
                        ev.write(json.dumps(dict(t=now(), event="lost_timeout", repo=rname, waited=round(time.time() - ts))) + "\n"); ev.flush()
                        continue
                    still.append((f, ts, rname)); continue
                r = f.get()
                if r.get("skipped_big"):
                    tot["skipped_big"] += 1
                    fbig.write(json.dumps(dict(t=now(), job=job, **{k: v for k, v in r.items() if k not in ("rows", "meta")})) + "\n"); fbig.flush()
                    if not a.big_pass:
                        continue
                    r = dict(repo=r["repo"], ok=False, rc=-2, http=None, err="big_pass_over_cap:" + r.get("reason", ""), sec=r.get("sec"))
                if not r["ok"] and r.get("http") in (403, 429):
                    throttled += 1
                    with lock:
                        pause.value = time.time() + back
                    ev.write(json.dumps(dict(t=now(), event="throttled", http=r["http"], consecutive=throttled, pause=back, repo=r["repo"])) + "\n"); ev.flush()
                    back = min(1800, back * 2)
                    if throttled >= 8:
                        (S / "fetch" / "STOP").write_text(json.dumps(dict(t=now(), reason="8 consecutive throttled replies", job=job)))
                        stop = 1
                    continue  # not logged done: retried by a later job
                if r["ok"]:
                    throttled, back = 0, 60
                    tot["ok"] += 1; tot["tar_bytes"] += r["tar_bytes"]; tot["eligible_bytes"] += r["counts"].get("eligible_bytes", 0)
                else:
                    tot["fail"] += 1
                batch.append(r); bbytes += sum(x[5] for x in r.get("rows", []))
                if bbytes >= BATCH_BYTES or len(batch) >= BATCH_REPOS:
                    flush()
            inflight = still
            if time.time() - last_rss > 600:
                last_rss = time.time()
                kids = [c.pid for c in mp.active_children()]
                pr, wr = rss_mb(), sum(rss_mb(k) for k in kids)
                rss["parent"] = max(rss["parent"], pr); rss["workers"] = max(rss["workers"], wr)
                el = time.time() - t_start
                ev.write(json.dumps(dict(t=now(), event="status", ok=tot["ok"], fail=tot["fail"], skipped_big=tot["skipped_big"],
                                         lost_timeout=tot["lost_timeout"], inflight=len(inflight), repos_per_s=round(tot["ok"] / max(el, 1), 3),
                                         mb_per_s=round(tot["tar_bytes"] / 1e6 / max(el, 1), 1), rss_parent_mb=pr, rss_workers_mb=wr,
                                         batch_mb=round(bbytes / 1e6))) + "\n"); ev.flush()
            time.sleep(0.05)
        flush()
    el = time.time() - t_start
    ru_self = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    ru_kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024
    ev.write(json.dumps(dict(t=now(), event="end", job=job, seconds=round(el), repos_per_s=round(tot["ok"] / max(el, 1), 3),
                             mb_per_s=round(tot["tar_bytes"] / 1e6 / max(el, 1), 1), peak_rss_parent_mb=max(ru_self, rss["parent"]),
                             peak_rss_largest_child_mb=ru_kids, peak_rss_workers_sum_mb=rss["workers"], big_pass=a.big_pass, **tot)) + "\n"); ev.flush()
    left = len(todo) - tot["ok"] - tot["fail"] - (0 if a.big_pass else tot["skipped_big"])
    print(json.dumps(dict(tier=a.tier, ok=tot["ok"], fail=tot["fail"], left=left, seconds=round(el))), flush=True)
    if stop:
        sys.exit(3)
    if left == 0 and not (S / "fetch" / "STOP").exists():
        name = "complete_big.json" if a.big_pass else "complete.json"
        (fd / name).write_text(json.dumps(dict(tier=a.tier, t=now(), repos=len(repos), skipped_big=len(big) + tot["skipped_big"])))


if __name__ == "__main__":
    main()

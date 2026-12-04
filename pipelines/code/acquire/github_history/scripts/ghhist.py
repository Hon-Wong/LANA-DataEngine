"""Commit and pull-request history from GitHub repositories (Claude 623cf627, 2026-11-15).

Han (2026-11-15): "code最好还是organic的数据，代码+commit+好的PR" ... "抓吧". The fresh-GitHub fetch (codedl8k ghf_fetch.py)
takes codeload tarballs of HEAD only, so its repositories have no history. This tool adds it, without a GitHub token:

  worker  one repository: bare single-branch clone of the default branch over https (no API), then
          git fetch '+refs/pull/*/head:refs/pull/*/head' (pull-request heads are public refs);
          commits: every non-merge commit of the default branch, message + unified diff of code files only;
          pull requests: per refs/pull/N/head, diff merge-base(default, head)..head on code files + commit messages,
          merged_proxy = head is an ancestor of the default branch (true for merge commits and fast-forwards; squash
          merges show as false). Titles, descriptions and review comments are not in git (they need GH Archive or the API).
          Writes <out>/repos/<key>/{commits,prs}.parquet and prints one JSON stats line.
  driver  a list of repositories (JSONL with full_name, default_branch, size_kb, stars, created_at, tier): runs workers
          as separate processes (the login-node CPU limit is per process), politely, resumable through done.jsonl.
  sample  draws the pilot list from the fetch's done.jsonl + discover repos.jsonl (hash order, per tier).

Filters on diffs (same rules as the snapshot fetch, gh_pilot.py): PATH_RE (lock files, minified, maps, generated),
VENDOR_RE, binary extensions; only files whose extension is a programming language in CODE_EXT. A file diff over
FILE_DIFF_CAP bytes is dropped; a commit whose kept diff exceeds COMMIT_DIFF_CAP is kept with its message but its diff is
replaced by a file list (counted separately). Root commits are flagged: their diff repeats the snapshot.
"""
import argparse, base64, glob, hashlib, json, os, re, shutil, signal, subprocess, sys, time

THROTTLE_RE = re.compile(r'rate limit|too many requests|RPC failed; HTTP (401|429)|returned error: 429|HTTP/[0-9.]+ 429', re.I)
# 2026-11-20 (2nd fix): 403 is a throttle only with rate-limit wording; DMCA takedowns, blocked/disabled repos and
# suspended accounts also answer 403 and are permanent
PERMANENT_RE = re.compile(r'Repository not found|dmca|access blocked|has been disabled|contact for more information', re.I)


def is_throttle(err):
    """2026-11-20: a bare '429' matched repository names (yuseung0429, ...b429..., hz378904298) inside 'Repository not
    found' errors and paused the drivers (8 in a row would have written a global STOP)."""
    return bool(THROTTLE_RE.search(err)) and not PERMANENT_RE.search(err)
from pathlib import Path


def _no_thp():
    """2026-11-16: disable transparent huge pages for this process and its children (prctl PR_SET_THP_DISABLE = 41,
    inherited across fork and execve). The login nodes run THP=always after ~11 days of uptime; allocations there spent
    most of their time in the kernel: one GH Archive pr merge took 493 s wall / 342 s sys with THP and 26 s / 6 s without."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(41, 1, 0, 0, 0)
    except Exception:
        pass


_no_thp()

TOK_PER_BYTE = 0.2811          # gh_pilot.py, measured on fresh GitHub code
FILE_DIFF_CAP = 50_000
COMMIT_DIFF_CAP = 200_000
MSG_CAP = 20_000
MAX_COMMITS = 20_000           # most recent first
MAX_PRS = 3_000                # highest numbers first
MAX_SIZE_KB = 300_000          # repository size from discovery; bigger ones are skipped (logged)
GIT_TIMEOUT = 900

PATH_RE = re.compile(  # verbatim gh_pilot.py / rawcode.py
    r"(?P<lock>/(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|composer\.lock|gemfile\.lock|cargo\.lock|poetry\.lock"
    r"|pipfile\.lock|go\.sum|podfile\.lock|packages\.lock\.json|mix\.lock|pubspec\.lock|flake\.lock|bun\.lockb)$)"
    r"|(?P<minname>[.-]min\.(?:js|css|mjs)$|\.bundle\.js$|\.chunk\.(?:js|css)$|\.prod\.js$)"
    r"|(?P<map>\.(?:js|css)\.map$|\.map$)"
    r"|(?P<gen>_pb2(?:_grpc)?\.py$|\.pb\.(?:go|cc|h)$|\.pb\.gw\.go$|\.g\.dart$|\.freezed\.dart$|\.designer\.cs$"
    r"|\.g\.(?:cs|i\.cs)$|\.generated\.\w+$|_generated\.\w+$|\.gen\.\w+$|/generated/|/gen-src/|/autogen/)")
VENDOR_RE = re.compile(  # verbatim gh_pilot.py
    r"(^|/)(node_modules|bower_components|jspm_packages|vendor|vendors|third[_-]?party|3rdparty|external|externals|extern"
    r"|deps|Pods|Carthage|\.venv|venv|virtualenv|site-packages|dist-packages|__pycache__|\.tox|\.mypy_cache|\.gradle"
    r"|\.idea|\.vs|\.next|\.nuxt|\.svelte-kit|\.angular|\.yarn|\.pnpm-store|\.cache|dist|build|out|target|bin|obj"
    r"|coverage|htmlcov|\.terraform|Godeps|packages)/", re.I)
CODE_EXT = {
    'py': 'Python', 'pyi': 'Python', 'ipynb': None,
    'c': 'C', 'h': 'C', 'cc': 'C++', 'cpp': 'C++', 'cxx': 'C++', 'hpp': 'C++', 'hh': 'C++', 'hxx': 'C++', 'cu': 'CUDA',
    'java': 'Java', 'kt': 'Kotlin', 'kts': 'Kotlin', 'scala': 'Scala', 'groovy': 'Groovy', 'gradle': 'Groovy',
    'js': 'JavaScript', 'mjs': 'JavaScript', 'cjs': 'JavaScript', 'jsx': 'JavaScript', 'ts': 'TypeScript', 'tsx': 'TypeScript',
    'vue': 'Vue', 'svelte': 'Svelte', 'php': 'PHP', 'rb': 'Ruby', 'go': 'Go', 'rs': 'Rust', 'cs': 'C#', 'fs': 'F#',
    'swift': 'Swift', 'm': 'Objective-C', 'mm': 'Objective-C++', 'dart': 'Dart', 'lua': 'Lua', 'pl': 'Perl', 'pm': 'Perl',
    'r': 'R', 'jl': 'Julia', 'hs': 'Haskell', 'ml': 'OCaml', 'mli': 'OCaml', 'ex': 'Elixir', 'exs': 'Elixir', 'erl': 'Erlang',
    'clj': 'Clojure', 'zig': 'Zig', 'nim': 'Nim', 'sol': 'Solidity', 'sql': 'SQL', 'sh': 'Shell', 'bash': 'Shell',
    'zsh': 'Shell', 'ps1': 'PowerShell', 'asm': 'Assembly', 's': 'Assembly', 'v': 'Verilog', 'sv': 'SystemVerilog',
    'vhd': 'VHDL', 'f90': 'Fortran', 'f': 'Fortran', 'cmake': 'CMake', 'proto': 'Protobuf', 'tf': 'HCL',
}
CODE_EXT = {k: v for k, v in CODE_EXT.items() if v}
NAMES = {'Makefile': 'Makefile', 'Dockerfile': 'Dockerfile', 'CMakeLists.txt': 'CMake'}
SENT = '\x00\x01GHHIST\x01\x00'


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def lang_of(path):
    base = path.rsplit('/', 1)[-1]
    if base in NAMES:
        return NAMES[base]
    if '.' not in base:
        return None
    return CODE_EXT.get(base.rsplit('.', 1)[-1].lower())


def keep_path(path):
    p = '/' + path
    if PATH_RE.search(p.lower()) or VENDOR_RE.search(path):
        return None
    return lang_of(path)


def repo_key(full):
    return hashlib.sha1(full.encode()).hexdigest()[:16]


_AUTH = None


def auth_env():
    """2026-11-17: authenticated clones (GitHub token of Han's secondary account W-Hhan, ~/.config/claude_gh/token, mode
    600). Anonymous clones hit GitHub's per-address limit (~3k/h, then 401); a pilot on login07 had 300/300 anonymous
    clones refused and 300/300 authenticated ones accepted, back to back. The token goes to git only through GIT_CONFIG_*
    environment variables (not argv, URLs or logs). GHHIST_AUTH=0 switches it off."""
    global _AUTH
    if _AUTH is None:
        _AUTH = {}
        p = os.path.expanduser('~/.config/claude_gh/token')
        if os.environ.get('GHHIST_AUTH', '1') != '0' and os.path.exists(p):
            tok = open(p).read().strip()
            if tok:
                _AUTH = dict(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
                             GIT_CONFIG_VALUE_0='AUTHORIZATION: basic ' + base64.b64encode(('x-access-token:' + tok).encode()).decode())
    return _AUTH


def git(args, cwd=None, timeout=None, binary=False):
    if timeout is None:  # 2026-11-30: read at call time (process --timeout-mult raises it for the big-repo retry pass)
        timeout = GIT_TIMEOUT
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='/bin/true', LC_ALL='C', **auth_env())
    # 2026-11-16: pack.threads=2; index-pack otherwise starts ~1 thread per core and 80 parallel clones saturated the
    # shared login nodes (GH Archive hour processes' CPU time rose from ~10 s to 200-400 s, close to the 600 s kill)
    # 2026-11-30: own process group, killed as a whole on timeout. subprocess.run(timeout=) killed only `git clone`; its
    # `git index-pack` child kept running re-parented to init (272 such orphans held ~96 GB over four login nodes).
    cmd = ['git', '-c', 'pack.threads=2'] + args
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    try:
        so, se = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        raise subprocess.TimeoutExpired(cmd, timeout)
    out = so if binary else so.decode('utf-8', 'replace')
    return p.returncode, out, se.decode('utf-8', 'replace')


def split_file_diffs(diff_text):
    """Split `git log -p` / `git diff` output of one commit into (path, text) per file."""
    parts, cur, path = [], [], None
    for line in diff_text.split('\n'):
        if line.startswith('diff --git '):
            if cur:
                parts.append((path, '\n'.join(cur)))
            cur, path = [line], None
            m = re.match(r'diff --git a/(.*) b/(.*)$', line)
            if m:
                path = m.group(2)
        elif cur:
            cur.append(line)
            if line.startswith('+++ b/'):
                path = line[6:]
    if cur:
        parts.append((path, '\n'.join(cur)))
    return parts


def filter_diff(diff_text):
    """Keep code files only. Returns (kept_text, n_files_kept, langs, dropped_big, only_added)."""
    kept, langs, big, added_only = [], {}, 0, True
    for path, txt in split_file_diffs(diff_text):
        if not path:
            continue
        lang = keep_path(path)
        if not lang or 'Binary files ' in txt[:2000]:
            continue
        if len(txt.encode('utf-8', 'replace')) > FILE_DIFF_CAP:
            big += 1
            continue
        if '\nnew file mode' not in txt[:400]:
            added_only = False
        kept.append(txt)
        langs[lang] = langs.get(lang, 0) + 1
    return '\n'.join(kept), len(kept), langs, big, (added_only and bool(kept))


def worker(a):
    t0 = time.time()
    full, branch = a.repo, a.branch
    root = Path(a.out)
    tmp = (root / 'tmp' / repo_key(full)).resolve()
    assert str(tmp).startswith(str((root / 'tmp').resolve()) + '/'), tmp
    dst = root / 'repos' / repo_key(full)
    st = dict(repo=full, key=repo_key(full), ok=False, t=now())
    try:
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        url = 'https://github.com/' + full + '.git'
        rc, _, err = git(['clone', '--bare', '--quiet', '--no-tags', '--single-branch', '--branch', branch, url, str(tmp)])
        st['clone_sec'] = round(time.time() - t0, 1)
        if rc != 0:
            st['error'] = 'clone: ' + err.strip()[-300:]
            st['throttled'] = is_throttle(err)
            return st
        t1 = time.time()
        rc, _, err = git(['fetch', '--quiet', '--no-tags', 'origin', '+refs/pull/*/head:refs/pull/*/head'], cwd=tmp)
        st['pr_fetch_sec'] = round(time.time() - t1, 1)
        st['pr_fetch_rc'] = rc
        if rc != 0:
            st['pr_fetch_err'] = err.strip()[-300:]
            if is_throttle(err):
                st['throttled'] = True
        st['pack_bytes'] = sum(f.stat().st_size for f in tmp.rglob('*') if f.is_file())
        rows_c, rows_p = commits(tmp, branch, full, st), prs(tmp, branch, full, st)
        write_rows(dst, rows_c, rows_p, a.limits_tag)
        st['ok'] = True
    except subprocess.TimeoutExpired as e:
        st['error'] = 'timeout: ' + ' '.join(e.cmd[:3]) if isinstance(e.cmd, list) else 'timeout'
    except Exception as e:  # recorded, not raised: the driver logs it and moves on
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        st['sec'] = round(time.time() - t0, 1)
        st['cpu_sec'] = round(sum(os.times()[:4]), 1)
    return st


def commits(tmp, branch, full, st):
    fmt = '%x00%x01GHHIST%x01%x00' + '%H%x1f%P%x1f%aI%x1f%B%x1f'  # git expands %x00 / %x01 to SENT (argv cannot hold NUL)
    rc, out, err = git(['log', branch, '--no-merges', '-n', str(MAX_COMMITS), '-p', '--no-color', '--no-ext-diff',
                        '-M', '-U3', '--format=' + fmt], cwd=tmp)
    if rc != 0:
        st['log_error'] = err.strip()[-300:]
        return []
    roots = set(git(['rev-list', '--max-parents=0', branch], cwd=tmp)[1].split())
    rows, agg = [], dict(n_commits=0, n_commits_code=0, n_commits_capped=0, commit_msg_bytes=0, commit_diff_bytes=0,
                         commit_diff_bytes_root=0, commit_diff_bytes_added_only=0, files_dropped_big=0)
    for chunk in out.split(SENT)[1:]:
        f = chunk.split('\x1f', 4)
        if len(f) < 5:
            continue
        sha, parents, date, msg, diff = f[0], f[1], f[2], f[3].strip(), f[4]
        agg['n_commits'] += 1
        kept, nf, langs, big, added_only = filter_diff(diff)
        agg['files_dropped_big'] += big
        if nf == 0:
            continue
        agg['n_commits_code'] += 1
        capped = len(kept.encode('utf-8', 'replace')) > COMMIT_DIFF_CAP
        if capped:
            agg['n_commits_capped'] += 1
            kept = ''
        msg = msg[:MSG_CAP]
        b = len(kept.encode('utf-8', 'replace'))
        agg['commit_msg_bytes'] += len(msg.encode('utf-8', 'replace'))
        agg['commit_diff_bytes'] += b
        if sha in roots:
            agg['commit_diff_bytes_root'] += b
        if added_only:
            agg['commit_diff_bytes_added_only'] += b
        rows.append(dict(repo=full, sha=sha, parents=parents, date=date, message=msg, diff=kept, n_files=nf,
                         langs=json.dumps(langs, sort_keys=True), is_root=sha in roots, added_only=added_only,
                         diff_capped=capped, diff_bytes=b))
    st.update(agg)
    return rows


def prs(tmp, branch, full, st):
    rc, out, _ = git(['for-each-ref', '--format=%(refname) %(objectname)', 'refs/pull/'], cwd=tmp)
    refs = []
    for line in out.split('\n'):
        m = re.match(r'refs/pull/(\d+)/head ([0-9a-f]+)$', line.strip())
        if m:
            refs.append((int(m.group(1)), m.group(2)))
    refs.sort(reverse=True)
    st['n_prs'] = len(refs)
    rows, agg = [], dict(n_prs_code=0, n_prs_merged_proxy=0, pr_diff_bytes=0, pr_msg_bytes=0, n_prs_capped=0, n_prs_nobase=0)
    for num, head in refs[:MAX_PRS]:
        rc, base, _ = git(['merge-base', branch, head], cwd=tmp, timeout=120)
        base = base.strip()
        if rc != 0 or not base:
            agg['n_prs_nobase'] += 1
            continue
        merged = git(['merge-base', '--is-ancestor', head, branch], cwd=tmp, timeout=120)[0] == 0
        if base == head:
            # head already inside the default branch history: the PR's own commits are base's ancestors; skip the diff
            agg['n_prs_merged_proxy'] += 1
            rows.append(dict(repo=full, number=num, head=head, base=base, merged_proxy=True, n_commits=0, messages='',
                             diff='', n_files=0, langs='{}', diff_capped=False, diff_bytes=0, ff_or_merged_at_base=True))
            continue
        rc, diff, _ = git(['diff', '--no-color', '--no-ext-diff', '-M', '-U3', base, head], cwd=tmp, timeout=300)
        kept, nf, langs, big, _ = filter_diff(diff if rc == 0 else '')
        msgs = git(['log', '--no-merges', '--format=%B%x1e', base + '..' + head], cwd=tmp, timeout=120)[1]
        ncom = msgs.count('\x1e')
        msgs = msgs.replace('\x1e', '\n').strip()[:MSG_CAP]
        capped = len(kept.encode('utf-8', 'replace')) > COMMIT_DIFF_CAP
        if capped:
            agg['n_prs_capped'] += 1
            kept = ''
        b = len(kept.encode('utf-8', 'replace'))
        if nf:
            agg['n_prs_code'] += 1
        agg['n_prs_merged_proxy'] += int(merged)
        agg['pr_diff_bytes'] += b
        agg['pr_msg_bytes'] += len(msgs.encode('utf-8', 'replace'))
        rows.append(dict(repo=full, number=num, head=head, base=base, merged_proxy=merged, n_commits=ncom, messages=msgs,
                         diff=kept, n_files=nf, langs=json.dumps(langs, sort_keys=True), diff_capped=capped, diff_bytes=b,
                         ff_or_merged_at_base=False))
    st.update(agg)
    return rows


def write_rows(dst, rows_c, rows_p, tag):
    import pyarrow as pa, pyarrow.parquet as pq
    dst.mkdir(parents=True, exist_ok=True)
    for name, rows in (('commits', rows_c), ('prs', rows_p)):
        if not rows:
            continue
        t = pa.Table.from_pylist(rows)
        tmpf = dst / ('.%s.parquet.tmp.%d' % (name, os.getpid()))  # 2026-11-26: per-process name (no shared tmp)
        pq.write_table(t, tmpf, compression='zstd')
        os.replace(tmpf, dst / ('%s.parquet' % name))
    (dst / 'limits.json').write_text(json.dumps(dict(tag=tag, FILE_DIFF_CAP=FILE_DIFF_CAP, COMMIT_DIFF_CAP=COMMIT_DIFF_CAP,
                                                     MAX_COMMITS=MAX_COMMITS, MAX_PRS=MAX_PRS)))


def driver(a):
    root = Path(a.out)
    (root / 'logs').mkdir(parents=True, exist_ok=True)
    done_f = root / 'done.jsonl'
    done = set()
    if done_f.exists():
        for l in done_f.read_text().splitlines():
            try:
                done.add(json.loads(l)['repo'])
            except Exception:
                pass
    todo = [json.loads(l) for l in Path(a.list).read_text().splitlines() if l.strip()]
    todo = [r for r in todo if r['full_name'] not in done]
    print(json.dumps(dict(t=now(), event='start', todo=len(todo), done=len(done), conc=a.conc)), flush=True)
    stop_f = root / 'STOP'
    deadline = time.time() + a.deadline_min * 60
    running, last_start, pause_until, throttled_run, back = {}, 0.0, 0.0, 0, 60
    me = os.path.abspath(__file__)
    py = sys.executable
    with open(done_f, 'a') as df:
        while (todo or running):
            for key, (p, rec, t0) in list(running.items()):
                if p.poll() is None:
                    if time.time() - t0 > GIT_TIMEOUT * 2 + 600:
                        p.kill()
                    continue
                out = p.stdout.read().decode('utf-8', 'replace').strip().split('\n')[-1] if p.stdout else ''
                del running[key]
                try:
                    st = json.loads(out)
                except Exception:
                    st = dict(repo=rec['full_name'], ok=False, error='worker output: ' + out[-200:], rc=p.returncode)
                st.update(tier=rec.get('tier'), stars=rec.get('stars'), size_kb=rec.get('size_kb'), created_at=rec.get('created_at'),
                          snap_eligible_bytes=rec.get('snap_eligible_bytes'))
                if st.get('throttled'):
                    throttled_run += 1
                    pause_until = time.time() + back
                    print(json.dumps(dict(t=now(), event='throttled', repo=st['repo'], consecutive=throttled_run, pause=back)), flush=True)
                    back = min(back * 2, 1800)
                    todo.append(rec)  # retry later, not logged done
                    if throttled_run >= 8:
                        stop_f.write_text(json.dumps(dict(t=now(), reason='8 consecutive throttled replies')))
                    continue
                throttled_run, back = 0, 60
                df.write(json.dumps(st) + '\n'); df.flush()
            if stop_f.exists() or time.time() > deadline:
                if not running:
                    break
                time.sleep(2)
                continue
            if todo and len(running) < a.conc and time.time() >= pause_until and time.time() - last_start >= a.gap:
                rec = todo.pop(0)
                if (rec.get('size_kb') or 0) > MAX_SIZE_KB:
                    df.write(json.dumps(dict(repo=rec['full_name'], ok=False, skipped='size_kb', size_kb=rec.get('size_kb'),
                                             tier=rec.get('tier'), t=now())) + '\n'); df.flush()
                    continue
                iso = [] if os.environ.get('GHHIST_NO_ISOLATE') == '1' else ['-I']  # local tests only
                cmd = ['nice', '-n', '10', py] + iso + [me, 'worker', '--out', str(root), '--repo', rec['full_name'],
                       '--branch', rec.get('default_branch') or 'main', '--limits-tag', a.limits_tag]
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=open(root / 'logs' / 'worker_stderr.log', 'ab'),
                                     stdin=subprocess.DEVNULL)
                running[rec['full_name']] = (p, rec, time.time())
                last_start = time.time()
            else:
                time.sleep(0.5)
    print(json.dumps(dict(t=now(), event='end', left=len(todo), stop=stop_f.exists())), flush=True)


def sample(a):
    import random
    G = Path(a.ghf)
    out = []
    for tier in a.tiers.split(','):
        meta = {}
        with open(G / 'discover' / tier / 'repos.jsonl') as f:
            for l in f:
                r = json.loads(l)
                meta[r['full_name']] = r
        ok = []
        with open(G / 'fetch' / tier / 'done.jsonl') as f:
            for l in f:
                r = json.loads(l)
                if r.get('ok') and r['repo'] in meta:
                    ok.append(r['repo'])
                    meta[r['repo']]['_snap_eligible_bytes'] = (r.get('counts') or {}).get('eligible_bytes')
        ok = sorted(set(ok), key=lambda s: hashlib.sha256(('%d|%s' % (a.seed, s)).encode()).hexdigest())
        for full in ok[:a.per_tier]:
            m = meta[full]
            out.append(dict(full_name=full, default_branch=m.get('default_branch'), size_kb=m.get('size_kb'),
                            stars=m.get('stars'), created_at=m.get('created_at'), pushed_at=m.get('pushed_at'),
                            language=m.get('language'), tier=tier, snap_eligible_bytes=m.get('_snap_eligible_bytes')))
    p = Path(a.out)
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.write_text(''.join(json.dumps(r) + '\n' for r in out))
    print('wrote %d repos to %s' % (len(out), p))


# ---------------------------------------------------------------------------------------------------------------------
# v2 (code-data session f92a5d38, 2026-11-16): full run split in two phases. The pilot spent ~21 s CPU per repository,
# almost all in `git log -p` and diff parsing, while clone + PR-ref fetch took ~5 s wall. Login nodes (the only hosts
# with internet) cap each process at 600 s CPU and are shared, so phase 1 only downloads: bare clone of the default
# branch + refs/pull/*/head, packed refs, one uncompressed tar per repository under <out>/bare/<key[:2]>/<key>.tar.
# Phase 2 (`process`, compute nodes, no internet) runs the unchanged commits()/prs() extraction on the tars.
# Days of work are shared across login nodes through O_EXCL claim files (as gharchive.py v7).
FETCH_MAX_SIZE_KB = 2_000_000   # bigger repositories are logged as skipped (separate pass later)
# 2026-11-24: small repositories (size known, <= SHM_MAX_KB) are cloned in /dev/shm and only the tar goes to scratch, and
# clones skip git's template dir (~15 sample hook files). With ~50 clones/s, the per-repo creates/deletes of a scratch
# tmp clone made Lustre metadata the bottleneck (median clone of a 0.25 MB repo 12 s vs 1 s into /dev/shm).
SHM_MAX_KB = 40_000
SHM_ROOT = Path('/dev/shm') / ('ghh_' + os.environ.get('USER', 'u'))
EMPTY_TMPL = SHM_ROOT.parent / (SHM_ROOT.name + '_tmpl')

# 2026-11-30 raw mode: the four login nodes sat at their 8-core cgroup quota (every CFS period throttled) and v6b ran at
# ~3k repos/h. Almost all of that CPU was `git index-pack` inside `git clone` (~168 core-s per GB of pack; v6b is full of
# 1 GB kernel forks). In raw mode phase 1 speaks git's smart-HTTP protocol (v0) itself: one GET of the ref advertisement,
# one POST that wants the default-branch tip plus the MAX_PRS highest refs/pull/N/head tips (the same objects as the
# clone + PR-ref fetch), and the side-band pack stream is written unindexed into the tar. Only the pack's SHA-1 trailer is
# checked here (~1 core-s/GB). Phase 2 (compute nodes) runs `git index-pack`, writes packed-refs/HEAD and then the
# unchanged commits()/prs(). Tar layout: raw.pack + refs.json. Switched on by <out>/RAW (read when a worker starts).
GIT_UA = 'git/2.43.7'


def _pkt(s):
    b = s.encode() if isinstance(s, str) else s
    return b'%04x' % (len(b) + 4) + b


def _pkt_lines(data):
    pos, out = 0, []
    while pos + 4 <= len(data):
        n = int(data[pos:pos + 4], 16)
        if n == 0:
            out.append(None); pos += 4
            continue
        out.append(data[pos + 4:pos + n]); pos += n
    return out


class _RawErr(Exception):
    pass


def raw_fetch(full, branch, dst, st, deadline):
    """Smart-HTTP v0 fetch of the default branch + PR heads into the tar <dst> (raw.pack, refs.json), written once.
    Raises _RawErr with a git-like message (so is_throttle()/PERMANENT_RE classify it as before)."""
    import requests, tarfile
    hdr = {'User-Agent': GIT_UA, 'Accept-Encoding': 'identity'}
    au = auth_env()
    if au:
        hdr['Authorization'] = au['GIT_CONFIG_VALUE_0'].split(': ', 1)[1]
    s = requests.Session()
    base = 'https://github.com/' + full + '.git'
    r = s.get(base + '/info/refs', params={'service': 'git-upload-pack'}, headers=hdr, timeout=(30, 300))
    if r.status_code != 200:
        body = r.text[:200].replace('\n', ' ')
        if r.status_code == 404 or 'not found' in body.lower():
            raise _RawErr('clone: remote: Repository not found. HTTP %d' % r.status_code)
        raise _RawErr('clone: RPC failed; HTTP %d %s' % (r.status_code, body))
    if 'git-upload-pack-advertisement' not in r.headers.get('Content-Type', ''):
        raise _RawErr('clone: not a smart-HTTP advertisement: ' + r.headers.get('Content-Type', '')[:80])
    url = r.url.split('/info/refs')[0]
    lines = _pkt_lines(r.content)
    refs, symref = {}, None
    for ln in lines[2:]:
        if ln is None:
            break
        ln = ln.rstrip(b'\n')
        if b'\0' in ln:
            ln, caps = ln.split(b'\0', 1)
            m = re.search(rb'symref=HEAD:(\S+)', caps)
            symref = m.group(1).decode() if m else None
        sha, name = ln.decode('utf-8', 'replace').split(' ', 1)
        refs[name] = sha
    if 'refs/heads/' + branch in refs:
        br = branch
    elif symref and symref.startswith('refs/heads/') and symref in refs:
        br = symref[len('refs/heads/'):]
        st['branch_fallback'] = True
    else:
        st['empty'] = not any(k.startswith('refs/heads/') for k in refs)
        raise _RawErr('clone: Remote branch %s not found (no default branch; %d refs)' % (branch, len(refs)))
    head = refs['refs/heads/' + br]
    nums = sorted({int(m.group(1)) for k in refs for m in [re.match(r'refs/pull/(\d+)/head$', k)] if m}, reverse=True)
    st['n_pr_remote'] = len(nums)
    prs = {str(n): refs['refs/pull/%d/head' % n] for n in nums[:MAX_PRS]}
    wants = list(dict.fromkeys([head] + list(prs.values())))
    caps = 'side-band-64k ofs-delta no-progress agent=' + GIT_UA
    body = b''.join([_pkt('want %s %s\n' % (wants[0], caps))] + [_pkt('want %s\n' % w) for w in wants[1:]]
                    + [b'0000', _pkt('done\n')])
    h2 = dict(hdr, **{'Content-Type': 'application/x-git-upload-pack-request',
                      'Accept': 'application/x-git-upload-pack-result'})
    r = s.post(url + '/git-upload-pack', data=body, headers=h2, stream=True, timeout=(30, 300))
    if r.status_code != 200:
        raise _RawErr('clone: RPC failed; HTTP %d %s' % (r.status_code, r.text[:200].replace('\n', ' ')))
    rd = r.raw

    def readn(n):
        parts, got = [], 0
        while got < n:
            b = rd.read(n - got)
            if not b:
                raise _RawErr('clone: early EOF (%d of %d bytes of a pkt-line)' % (got, n))
            parts.append(b); got += len(b)
        return parts[0] if len(parts) == 1 else b''.join(parts)

    part = dst.with_name('.' + dst.name + '.tmp')
    dst.parent.mkdir(parents=True, exist_ok=True)
    h, tail, size, started, err = hashlib.sha1(), b'', 0, False, None
    try:
        with open(part, 'wb') as f:
            f.write(b'\0' * 512)  # tar header of raw.pack, filled in once the size is known
            while True:
                if time.time() > deadline:
                    raise subprocess.TimeoutExpired(['git', 'raw', 'upload-pack'], GIT_TIMEOUT)
                n = int(readn(4), 16)
                if n == 0:
                    break
                p = readn(n - 4)
                if not started:
                    if p.startswith(b'NAK'):
                        started = True
                        continue
                    if p.startswith(b'ERR'):
                        raise _RawErr('clone: remote: ' + p.decode('utf-8', 'replace').strip()[:250])
                    continue
                band = p[0]
                if band == 1:
                    d = tail + p[1:] if tail else p[1:]
                    if len(d) > 20:
                        h.update(d[:-20]); f.write(d[:-20]); size += len(d) - 20; tail = d[-20:]
                    else:
                        tail = d
                elif band == 3:
                    err = p[1:].decode('utf-8', 'replace').strip()[:250]
            if err:
                raise _RawErr('clone: remote: ' + err)
            if len(tail) != 20 or h.digest() != tail:
                raise _RawErr('clone: pack checksum mismatch (%d bytes)' % (size + len(tail)))
            f.write(tail); size += 20
            meta = dict(repo=full, url=url, branch=br, head=head, prs=prs, pack_sha=tail.hex(), pack_bytes=size,
                        n_refs=len(refs), t=now())
            mj = json.dumps(meta).encode()
            f.write(b'\0' * ((-size) % 512))
            ti = tarfile.TarInfo('refs.json'); ti.size = len(mj); ti.mtime = int(time.time()); ti.mode = 0o644
            f.write(ti.tobuf(tarfile.USTAR_FORMAT)); f.write(mj + b'\0' * ((-len(mj)) % 512)); f.write(b'\0' * 1024)
            f.seek(0)
            ti = tarfile.TarInfo('raw.pack'); ti.size = size; ti.mtime = int(time.time()); ti.mode = 0o644
            f.write(ti.tobuf(tarfile.USTAR_FORMAT))
        with open(part, 'rb') as f:  # the pack must start with its signature
            f.seek(512)
            if f.read(4) != b'PACK':
                raise _RawErr('clone: stream is not a pack')
        os.replace(part, dst)
    finally:
        r.close()
        if part.exists():
            part.unlink()
    st.update(head=head, branch=br, n_pr_refs=len(prs), pack_bytes=size, tar_bytes=dst.stat().st_size, raw=True)


def raw_restore(tmp):
    """Phase 2: turn an unpacked raw tar (raw.pack + refs.json) into the bare repository the clone used to give."""
    meta = json.loads((tmp / 'refs.json').read_text())
    rc, _, err = git(['init', '--bare', '--quiet', str(tmp)], timeout=120)
    if rc != 0:
        raise RuntimeError('git init: ' + err.strip()[-200:])
    pk = tmp / 'objects' / 'pack' / ('pack-%s.pack' % meta['pack_sha'])
    os.replace(tmp / 'raw.pack', pk)
    rc, _, err = git(['index-pack', str(pk)], cwd=tmp, timeout=GIT_TIMEOUT * 2)
    if rc != 0:
        raise RuntimeError('index-pack: ' + err.strip()[-200:])
    refs = {'refs/heads/' + meta['branch']: meta['head']}
    refs.update({'refs/pull/%s/head' % n: sha for n, sha in meta['prs'].items()})
    (tmp / 'packed-refs').write_text('# pack-refs with: peeled fully-peeled sorted \n'
                                     + ''.join('%s %s\n' % (refs[k], k) for k in sorted(refs)))
    (tmp / 'HEAD').write_text('ref: refs/heads/%s\n' % meta['branch'])
    (tmp / 'refs.json').unlink()
    return meta


def raw_fetch_worker(a, t0):
    full, branch = a.repo, a.branch
    root = Path(a.out)
    key = repo_key(full)
    dst = root / 'bare' / key[:2] / (key + '.tar')
    st = dict(repo=full, key=key, ok=False, t=now(), host=os.uname().nodename.split('.')[0], authed=bool(auth_env()))
    try:
        raw_fetch(full, branch, dst, st, t0 + GIT_TIMEOUT)
        st['clone_sec'] = round(time.time() - t0, 1)
        st['pr_fetch_sec'] = 0.0
        st['ok'] = True
    except _RawErr as e:
        err = str(e)
        st['error'] = err[-300:]
        if st.get('empty'):  # no branch at all: the clone path logged these ok with an empty head; nothing to retry
            st['skipped'] = 'empty'
        st['throttled'] = is_throttle(err)
        # 2026-11-30: only 401 means bad credentials. A disabled repository answers 403 "Repository 'x' is disabled";
        # flagging it auth paused the fdriver 60 s each time (8 in a row would write STOP). The clone path never set
        # auth for 403 either.
        st['auth'] = 'HTTP 401' in err and not st['throttled'] and not PERMANENT_RE.search(err)
    except subprocess.TimeoutExpired as e:
        st['error'] = 'timeout: ' + ' '.join(e.cmd[:3])
    except Exception as e:
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    finally:
        st['sec'] = round(time.time() - t0, 1)
        st['cpu_sec'] = round(sum(os.times()[:4]), 1)
    return st


def fetch_worker(a):
    t0 = time.time()
    try:  # 2026-11-30: be the OOM killer's first choice (git children inherit); the per-user memory cgroup killed the
        with open('/proc/self/oom_score_adj', 'w') as f:  # fdriver on login07/login02 and its workers' results were lost
            f.write('500')
    except OSError:
        pass
    if getattr(a, 'raw', False) and not getattr(a, 'shallow', False):
        return raw_fetch_worker(a, t0)
    full, branch = a.repo, a.branch
    root = Path(a.out)
    key = repo_key(full)
    size_kb = getattr(a, 'size_kb', None)
    if size_kb is not None and 0 <= size_kb <= SHM_MAX_KB and Path('/dev/shm').is_dir():
        tmp = SHM_ROOT / key
    else:
        tmp = (root / 'tmp' / key).resolve()
        assert str(tmp).startswith(str((root / 'tmp').resolve()) + '/'), tmp
    try:
        EMPTY_TMPL.mkdir(parents=True, exist_ok=True)
        tmpl = ['--template=' + str(EMPTY_TMPL)]
    except OSError:
        tmpl = []
    dst = root / 'bare' / key[:2] / (key + '.tar')
    st = dict(repo=full, key=key, ok=False, t=now(), host=os.uname().nodename.split('.')[0], authed=bool(auth_env()))
    try:
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        url = 'https://github.com/' + full + '.git'
        # shallow (repositories > 1 GB): HEAD commit, its trees and only blobs <= 100 kB (the snapshot fetch drops bigger
        # files anyway); no history, no PR refs
        extra = ['--depth', '1', '--filter=blob:limit=100k'] if getattr(a, 'shallow', False) else []
        rc, _, err = git(['clone', '--bare', '--quiet', '--no-tags', '--single-branch'] + tmpl + extra + ['--branch', branch, url, str(tmp)],
                         timeout=GIT_TIMEOUT * 2 if extra else GIT_TIMEOUT)
        if rc != 0 and re.search(r'Could not find remote branch|Remote branch .* not found', err):
            shutil.rmtree(tmp, ignore_errors=True)
            st['branch_fallback'] = True
            rc, _, err = git(['clone', '--bare', '--quiet', '--no-tags', '--single-branch'] + tmpl + extra + [url, str(tmp)])
        st['clone_sec'] = round(time.time() - t0, 1)
        st['shallow'] = bool(extra)
        st['shm'] = str(tmp).startswith(str(SHM_ROOT))
        if rc != 0:
            st['error'] = 'clone: ' + err.strip()[-300:]
            # 2026-11-16: GitHub answers anonymous clones above ~3k repos/h per address with HTTP 401 ("RPC failed; HTTP 401")
            st['throttled'] = is_throttle(err)
            st['auth'] = bool(re.search(r'Authentication failed|could not read Username|terminal prompts disabled', err)) \
                and 'Repository not found' not in err  # deleted / private repos also end in 'Authentication failed'
            return st
        t1 = time.time()
        nums = []
        if getattr(a, 'shallow', False):
            rc, err = 0, ''
        # only the MAX_PRS highest-numbered PR heads (= what phase 2 reads); a fork-tutorial repo has ~38k of them
        if not getattr(a, 'shallow', False):
            rc, out, err = git(['ls-remote', 'origin', 'refs/pull/*/head'], cwd=tmp, timeout=300)
            nums = sorted({int(m) for m in re.findall(r'refs/pull/(\d+)/head', out)}, reverse=True) if rc == 0 else []
            st['n_pr_remote'] = len(nums)
        nums = nums[:MAX_PRS]
        for i in range(0, len(nums), 500):
            specs = ['+refs/pull/%d/head:refs/pull/%d/head' % (n, n) for n in nums[i:i + 500]]
            rc, _, err = git(['fetch', '--quiet', '--no-tags', 'origin'] + specs, cwd=tmp)
            if rc != 0:
                break
        st['pr_fetch_sec'] = round(time.time() - t1, 1)
        st['pr_fetch_rc'] = rc
        if rc != 0:
            st['pr_fetch_err'] = err.strip()[-300:]
            if is_throttle(err):
                st['throttled'] = True
        git(['pack-refs', '--all', '--prune'], cwd=tmp, timeout=300)
        rc, out, _ = git(['for-each-ref', '--format=%(refname)'], cwd=tmp, timeout=300)
        refs = out.split()
        st['n_pr_refs'] = sum(1 for r in refs if r.startswith('refs/pull/'))
        rc, out, _ = git(['rev-parse', 'HEAD'], cwd=tmp, timeout=60)
        st['head'] = out.strip()
        rc, out, _ = git(['symbolic-ref', 'HEAD'], cwd=tmp, timeout=60)
        st['branch'] = out.strip().replace('refs/heads/', '')
        st['pack_bytes'] = sum(f.stat().st_size for f in tmp.rglob('*') if f.is_file())
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name('.' + dst.name + '.tmp')
        r = subprocess.run(['tar', '-cf', str(part), '-C', str(tmp), '.'], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=1800)
        if r.returncode != 0:
            st['error'] = 'tar: ' + r.stderr.decode('utf-8', 'replace')[-300:]
            part.unlink(missing_ok=True)
            return st
        os.replace(part, dst)
        st['tar_bytes'] = dst.stat().st_size
        st['ok'] = True
    except subprocess.TimeoutExpired as e:
        st['error'] = 'timeout: ' + ' '.join(e.cmd[:3]) if isinstance(e.cmd, list) else 'timeout'
    except Exception as e:
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        st['sec'] = round(time.time() - t0, 1)
        st['cpu_sec'] = round(sum(os.times()[:4]), 1)
    return st


def claim(claims, name, info):
    try:
        fd = os.open(str(Path(claims) / name), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    os.write(fd, (json.dumps(info) + '\n').encode()); os.close(fd)
    return True


def fdriver(a):
    """Phase-1 driver for one login node: repositories from the shared ordered list, taken by claim files; own run dir
    <out>/run_<host> (done.jsonl, logs). Throttled replies pause this driver with exponential back-off and release the
    claim for a retry; 8 in a row write <out>/STOP (all hosts stop). Exits after --cpu-exit s of own CPU."""
    root = Path(a.out)
    host = os.uname().nodename.split('.')[0]
    run = root / ('run_' + host + getattr(a, 'run_tag', ''))  # 2026-11-25: --run-tag, two serial jobs can share a node
    (run / 'logs').mkdir(parents=True, exist_ok=True)
    claims = root / 'claims'
    claims.mkdir(exist_ok=True)
    try:  # 2026-11-24: clone dirs in /dev/shm left by killed workers (they hold RAM)
        for d in SHM_ROOT.iterdir() if SHM_ROOT.is_dir() else []:
            if time.time() - d.stat().st_mtime > 7200:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass
    recs = [json.loads(l) for l in Path(a.list).read_text().splitlines() if l.strip()]
    # 2026-11-16: skip repositories already recorded by any host without touching their claim files (a restart used to
    # retry ~140k O_EXCL creates on Lustre one by one before it could start anything new)
    seen, retry = set(), set()
    # 2026-12-04: the full scan of every host's done.jsonl took ~2 min of the 520 s CPU budget per restart, grew with every
    # list, and kept every repository name of every list in memory (39M names now, ~190M after the B lists). Only names of
    # this list are kept now. The first start of a list on this host scans everything once and writes
    # <run>/seen_cache/<list>.txt (this list's names already recorded, 'R' = retry pending) plus the size of every done
    # file at that moment into <run>/seen_offsets.json; later starts read the cache and only the done files' tails.
    # Repositories of other lists are still skipped by their claim files, as before.
    names = {r['full_name'] for r in recs}
    sf = run / 'seen_offsets.json'
    try:
        soff = json.loads(sf.read_text())
    except (OSError, ValueError):
        soff = {}
    lkey = str(Path(a.list).resolve())
    ent = soff.get(lkey)
    cache = run / 'seen_cache' / (Path(a.list).name + '.txt')
    first = not (isinstance(ent, dict) and isinstance(ent.get('sizes'), dict) and cache.exists())
    offs = {} if first else ent['sizes']
    ncache = 0
    if not first:
        with open(cache, encoding='utf-8') as fh:
            for l in fh:
                l = l.rstrip('\n')
                if len(l) > 2:
                    seen.add(l[2:]); ncache += 1
                    if l[0] == 'R':
                        retry.add(l[2:])
    new_sizes, nread = {}, 0
    for f in sorted(root.glob('run_*/done.jsonl')):
        try:
            fh = open(f, 'rb')
        except OSError:
            continue
        with fh:
            bpos = offs.get(str(f), 0)
            if bpos:
                fh.seek(bpos)
            for lb in fh:
                if not lb.endswith(b'\n'):
                    break  # a record still being written; its repository keeps its claim file
                bpos += len(lb); nread += 1
                l = lb.decode('utf-8', 'replace')
                i = l.find('"repo": "')
                if i >= 0:
                    j = l.find('"', i + 9)
                    if j < 0:
                        continue
                    name = l[i + 9:j]
                    if name not in names:
                        continue
                    seen.add(name)
                    if 'RPC failed; HTTP 401' in l or '"throttled": true' in l:
                        retry.add(name)  # throttled replies are retried once, under a second claim name
                    elif '"ok": true' in l:
                        retry.discard(name)
            new_sizes[str(f)] = bpos
    names = None
    if first:
        try:
            cache.parent.mkdir(exist_ok=True)
            tmp_c = cache.with_name('.%s.%d' % (cache.name, os.getpid()))
            with open(tmp_c, 'w', encoding='utf-8') as fh:
                for n in seen:
                    fh.write(('R ' if n in retry else 'S ') + n + '\n')
            os.replace(tmp_c, cache)
            soff[lkey] = dict(sizes=new_sizes, cache=str(cache), t=now(), n=len(seen))
            tmp_sf = run / ('.seen_offsets.json.%d' % os.getpid())
            tmp_sf.write_text(json.dumps(soff))
            os.replace(tmp_sf, sf)
        except OSError:
            pass
    print(json.dumps(dict(t=now(), event='seen', first=first, cached=ncache, lines=nread, seen=len(seen))), flush=True)
    recs = [r for r in recs if r['full_name'] not in seen or r['full_name'] in retry]
    # 2026-12-01: <out>/PARTS = {"n": 4, "login01": 0, ...}. All drivers used to walk the same order, so each start needed
    # ~4 O_EXCL claim attempts (the other hosts had taken the rest); on login05 failed creates in the huge claims dir hit
    # 70-100 ms and its rate halved. A listed host now walks its hash share of the list first and the others' after
    # (claims still prevent duplicates, contention only at the tail). Unlisted runs (serial slots) keep list order.
    try:
        pj = json.loads((root / 'PARTS').read_text())
        k = pj.get(host + getattr(a, 'run_tag', ''))
        if k is not None:
            n = int(pj['n'])
            part = [int(hashlib.md5(r['full_name'].lower().encode()).hexdigest()[:8], 16) % n == k for r in recs]
            recs = [r for r, m in zip(recs, part) if m] + [r for r, m in zip(recs, part) if not m]
            print(json.dumps(dict(t=now(), event='parts', part=k, n=n, mine=sum(part), total=len(recs))), flush=True)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    stops = [root / 'STOP', run / 'STOP']
    print(json.dumps(dict(t=now(), event='start', host=host, pid=os.getpid(), list=len(recs), conc=a.conc)), flush=True)
    running, last_start, pause_until, throttled_run, back, pos, conc_t = {}, 0.0, 0.0, 0, 60, 0, 0.0
    halt_t = None
    me, py = os.path.abspath(__file__), sys.executable
    iso = [] if os.environ.get('GHHIST_NO_ISOLATE') == '1' else ['-I']
    # 2026-12-02: one append handle for all workers' stderr. Opening the log per spawn cost one more Lustre metadata RPC
    # per repository; on a login node with create/open latency spikes (login07: p90 31 ms, max 171 ms) the driver spent
    # ~40% of its time in D state and ran at ~60% of the other hosts' rate.
    errf = open(run / 'logs' / 'worker_stderr.log', 'ab')
    with open(run / 'done.jsonl', 'a') as df:
        while True:
            if time.time() - conc_t > 30:  # <run>/CONC overrides --conc (change concurrency without a restart)
                conc_t = time.time()
                try:
                    c = int((run / 'CONC').read_text().strip())
                    if c != a.conc and 0 <= c <= 128:  # 2026-11-22: cap 64 -> 128 (64/host gave +33%, still scaling)
                        print(json.dumps(dict(t=now(), event='conc', old=a.conc, new=c)), flush=True)
                        a.conc = c
                except (OSError, ValueError):
                    pass
                try:  # 2026-11-17: <run>/GAP overrides --gap the same way
                    g = float((run / 'GAP').read_text().strip())
                    if g != a.gap and 0.02 <= g <= 10:
                        print(json.dumps(dict(t=now(), event='gap', old=a.gap, new=g)), flush=True)
                        a.gap = g
                except (OSError, ValueError):
                    pass
            for full, (p, rec, t0) in list(running.items()):
                if p.poll() is None:
                    if time.time() - t0 > GIT_TIMEOUT * 2 + 2400:
                        p.kill()
                    continue
                out = p.stdout.read().decode('utf-8', 'replace').strip().split('\n')[-1] if p.stdout else ''
                del running[full]
                try:
                    st = json.loads(out)
                except Exception:
                    st = dict(repo=full, ok=False, error='worker output: ' + out[-200:], rc=p.returncode)
                st.update(tier=rec.get('tier'), stars=rec.get('stars'), size_kb=rec.get('size_kb'))
                if st.get('throttled') or st.get('auth'):
                    throttled_run += 1
                    pause_until = time.time() + back
                    print(json.dumps(dict(t=now(), event='throttled', repo=full, auth=st.get('auth'), consecutive=throttled_run,
                                          pause=back, err=(st.get('error') or '')[-160:])), flush=True)
                    back = min(back * 2, 1800)
                    if throttled_run >= 8:
                        (root / 'STOP').write_text(json.dumps(dict(t=now(), host=host, reason='8 consecutive throttled/auth replies')))
                    df.write(json.dumps(st) + '\n'); df.flush()  # logged (not ok); retried in a later pass
                    continue
                throttled_run, back = 0, 60
                df.write(json.dumps(st) + '\n'); df.flush()
            # <run>/RESTART: drain and exit without FDONE; ghh_loop.sh starts a new driver (picks up new code)
            halt = any(x.exists() for x in stops) or (run / 'RESTART').exists() or sum(os.times()[:2]) > a.cpu_exit
            if halt or pos >= len(recs):
                if not running:
                    break
                if halt:
                    # 2026-12-04: drain at most GHH_DRAIN_MAX s (default 240). Waiting for the slowest worker took up to
                    # 15 min per restart. Leftover workers get SIGTERM (their handler exits through the finally blocks, which
                    # remove partial tars), then SIGKILL; their claims are released so the repositories are fetched again.
                    if halt_t is None:
                        halt_t = time.time()
                    elif time.time() - halt_t > float(os.environ.get('GHH_DRAIN_MAX', '240')):
                        left = list(running.items())
                        for full, (p, rec, t0) in left:
                            try:
                                p.terminate()
                            except OSError:
                                pass
                        t_end = time.time() + 20
                        for full, (p, rec, t0) in left:
                            try:
                                p.wait(timeout=max(0.1, t_end - time.time()))
                            except subprocess.TimeoutExpired:
                                p.kill()
                                p.wait()
                            cname = repo_key(full.lower()) + ('.r1' if full in retry else '')
                            try:
                                (claims / cname).unlink()
                            except OSError:
                                pass
                            del running[full]
                        print(json.dumps(dict(t=now(), event='drain_cut', released=len(left))), flush=True)
                        continue
                time.sleep(2); continue
            if len(running) < a.conc and time.time() >= pause_until and time.time() - last_start >= a.gap:
                rec = None
                while pos < len(recs):
                    r = recs[pos]; pos += 1
                    cname = repo_key(r['full_name'].lower()) + ('.r1' if r['full_name'] in retry else '')
                    if claim(claims, cname, dict(host=host, pid=os.getpid(), t=now())):  # case-insensitive
                        rec = r; break
                if rec is None:
                    continue
                if (rec.get('size_kb') or 0) > FETCH_MAX_SIZE_KB and not a.shallow:
                    df.write(json.dumps(dict(repo=rec['full_name'], ok=False, skipped='size_kb', size_kb=rec.get('size_kb'),
                                             tier=rec.get('tier'), t=now())) + '\n'); df.flush()
                    continue
                cmd = ['nice', '-n', '10', py] + iso + [me, 'fetch', '--out', str(root), '--repo', rec['full_name'],
                       '--branch', rec.get('default_branch') or 'main']
                cmd += ['--shallow'] if a.shallow else []
                if isinstance(rec.get('size_kb'), int):  # 2026-11-24: lets small repos clone in /dev/shm
                    cmd += ['--size-kb', str(rec['size_kb'])]
                if not a.shallow and (root / 'RAW').exists():  # 2026-11-30: raw smart-HTTP fetch, indexed in phase 2
                    cmd += ['--raw']
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf,
                                     stdin=subprocess.DEVNULL)
                running[rec['full_name']] = (p, rec, time.time())
                last_start = time.time()
            elif len(running) < a.conc and time.time() >= pause_until:
                # 2026-11-17: only the gap is pending; a fixed 0.5 s sleep here capped launches at ~2/s per host
                time.sleep(max(0.01, a.gap - (time.time() - last_start)))
            else:
                time.sleep(0.2)
    print(json.dumps(dict(t=now(), event='end', pos=pos, of=len(recs), halt=[str(x) for x in stops if x.exists()],
                          restart=(run / 'RESTART').exists(), cpu=round(sum(os.times()[:2]), 1))), flush=True)
    try:
        (run / 'RESTART').unlink()
    except OSError:
        pass
    if pos >= len(recs) and not any(x.exists() for x in stops):
        (run / 'FDONE').write_text(now() + '\n')


def listall(a):
    """All discovered repositories of the tiers (snapshot fetch discover lists), tier order, hash order inside a tier."""
    G = Path(a.ghf)
    out, seen = [], set()
    for tier in a.tiers.split(','):
        rows = []
        with open(G / 'discover' / tier / 'repos.jsonl') as f:
            for l in f:
                r = json.loads(l)
                if r['full_name'].lower() in seen:  # GitHub names are case-insensitive
                    continue
                seen.add(r['full_name'].lower())
                rows.append(dict(full_name=r['full_name'], default_branch=r.get('default_branch'), size_kb=r.get('size_kb'),
                                 stars=r.get('stars'), created_at=r.get('created_at'), pushed_at=r.get('pushed_at'), tier=tier))
        rows.sort(key=lambda r: hashlib.sha256(('%d|%s' % (a.seed, r['full_name'])).encode()).hexdigest())
        out += rows
    p = Path(a.out)
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    p.write_text(''.join(json.dumps(r) + '\n' for r in out))
    print('wrote %d repos to %s' % (len(out), p))


# ---------------------------------------------------------------------------------------------------------------------
# Phase 2 (compute nodes, no internet): run the unchanged commits()/prs() extraction on the phase-1 tars.
# Repositories are taken with claim files <out>/proc/claims/<key> holding the Slurm job id; a claim of a job that is no
# longer running is stale and is taken over (atomic rename). Output <out>/proc/<key[:2]>/<key>/{commits,prs}.parquet,
# limits.json and done.json (stats). Nothing is written to node /tmp: the scratch dir is /dev/shm/<tag><jobid>.

def _running_jobs():
    try:
        r = subprocess.run(['squeue', '-h', '-u', os.environ.get('USER', ''), '-o', '%A'], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode != 0:  # 2026-11-27: a failed squeue (empty output) made every claim look stale
            return None
        return set(r.stdout.decode().split())
    except Exception:
        return None


def _pclaim(cdir, key, job, live, refresh=None):
    f = cdir / key
    try:
        fd = os.open(str(f), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, job.encode()); os.close(fd)
        return True
    except FileExistsError:
        pass
    try:
        owner = f.read_text().strip()
        mt = f.stat().st_mtime
    except OSError:
        return False
    if owner == job:
        return False
    if refresh is not None:
        # 2026-11-26: a squeue snapshot cannot judge a claim made after it. A job submitted after this one's snapshot
        # looked stale, both jobs processed the repository and the done.json rename race ended the job early.
        live, lt = refresh(mt)
        if mt > lt - 120:
            return False
    if live is None or owner in live:
        return False
    try:  # stale: only one taker wins the rename
        os.rename(str(f), str(f) + '.stale.' + job)
    except OSError:
        return False
    return _pclaim(cdir, key, job, live, refresh)


SHM_TAR_MAX = 1 << 30  # 2026-11-26: larger tars unpack on scratch (shm is node memory, shared by 32 workers)
_PID_INIT = [None]


def _tmp_dir(shm, root, key, tar):
    """Per-worker unpack dir: <shm>/<pid>/<key>, or <out>/proc/_tmp/<job>_<pid>/<key> for large tars.
    A pool worker that is OOM-killed never runs its finally block, and its unpacked repository stayed in /dev/shm for
    the rest of the job; leaks accumulated until untar failed with ENOSPC (2026-11-26). Each worker therefore clears its
    own dir on its first task and removes the dirs of dead workers."""
    pid = os.getpid()
    big = root / 'proc' / '_tmp' / ('%s_%d' % (os.environ.get('SLURM_JOB_ID') or 'local', pid))
    mine = Path(shm) / str(pid)
    if _PID_INIT[0] != pid:
        _PID_INIT[0] = pid
        shutil.rmtree(mine, ignore_errors=True); shutil.rmtree(big, ignore_errors=True)
        try:
            for d in os.listdir(shm):
                if d.isdigit() and int(d) != pid:
                    try:
                        os.kill(int(d), 0)
                    except ProcessLookupError:
                        shutil.rmtree(Path(shm) / d, ignore_errors=True)
                    except OSError:
                        pass
        except OSError:
            pass
    try:
        large = tar.stat().st_size > SHM_TAR_MAX
    except OSError:
        large = False
    return (big if large else mine) / key


def process_one(args):
    rec, out, shm, tag = args
    t0 = time.time()
    key, full = rec['key'], rec['repo']
    branch = rec.get('branch') or 'HEAD'
    root = Path(out)
    tar = root / 'bare' / key[:2] / (key + '.tar')
    dst = root / 'proc' / key[:2] / key
    tmp = _tmp_dir(shm, root, key, tar)
    st = dict(repo=full, key=key, ok=False, t=now(), host=os.uname().nodename.split('.')[0], job=os.environ.get('SLURM_JOB_ID'))
    try:
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        r = subprocess.run(['tar', '-xf', str(tar), '-C', str(tmp)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=1800)
        if r.returncode != 0:
            st['error'] = 'untar: ' + r.stderr.decode('utf-8', 'replace')[-200:]
            return st
        if (tmp / 'refs.json').exists():  # 2026-11-30: raw-mode tar (unindexed pack); see raw_fetch()
            t1 = time.time()
            meta = raw_restore(tmp)
            branch = meta['branch']
            st['raw'] = True; st['index_sec'] = round(time.time() - t1, 1)
        rows_c, rows_p = commits(tmp, branch, full, st), prs(tmp, branch, full, st)
        write_rows(dst, rows_c, rows_p, tag)
        st['ok'] = True
    except subprocess.TimeoutExpired as e:
        st['error'] = 'timeout: ' + ' '.join(e.cmd[:3]) if isinstance(e.cmd, list) else 'timeout'
    except Exception as e:
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        st['sec'] = round(time.time() - t0, 1)
    if not st['ok'] and str(st.get('error', '')).startswith(('MemoryError', 'timeout')):
        # 2026-11-30: huge histories (MemoryError at 32 workers/node, or git past its timeout) failed again in every later
        # job; mark them so normal jobs skip them and a `process --retry-failed` pass (few workers, longer timeouts) takes them
        try:
            dst.mkdir(parents=True, exist_ok=True)
            fj = dst / 'failed.json'
            n_prev = json.loads(fj.read_text()).get('attempts', 0) if fj.exists() else 0
            tmpf = dst / ('.failed.json.tmp.%d' % os.getpid())
            tmpf.write_text(json.dumps(dict(st, attempts=n_prev + 1)))
            os.replace(tmpf, fj)
        except (OSError, ValueError):
            pass
    if st['ok']:
        try:  # 2026-11-26: an exception here ended the whole job (imap_unordered re-raises it)
            dst.mkdir(parents=True, exist_ok=True)
            tmpd = dst / ('.done.json.tmp.%d' % os.getpid())
            tmpd.write_text(json.dumps(st))
            os.replace(tmpd, dst / 'done.json')
        except OSError as e:
            st['done_write_error'] = str(e)[:200]
    return st


def process(a):
    import multiprocessing as mp
    global GIT_TIMEOUT
    GIT_TIMEOUT = int(GIT_TIMEOUT * a.timeout_mult)  # fork pool workers inherit it
    root = Path(a.out)
    job = os.environ.get('SLURM_JOB_ID') or ('local%d' % os.getpid())
    deadline = time.time() + a.minutes * 60
    cdir = root / 'proc' / 'claims'; cdir.mkdir(parents=True, exist_ok=True)
    logd = root / 'proc' / 'logs'; logd.mkdir(parents=True, exist_ok=True)
    seen = set()

    def new_recs():  # ok phase-1 records not seen yet, in salted hash order (spreads hosts and tiers)
        got = []
        for f in sorted(glob.glob(str(root / 'run_*' / 'done.jsonl'))):
            for l in open(f):
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                if r.get('ok') and r['key'] not in seen:
                    seen.add(r['key']); got.append(r)
        got.sort(key=lambda r: hashlib.sha256(('%s|%s' % (a.salt, r['key'])).encode()).hexdigest())
        return got
    recs = new_recs()
    lv = dict(live=None, t=0.0, q=0.0)

    def refresh(mt=None):  # squeue snapshot (job ids, pending included) and its time; re-queried for newer claims
        if lv['q'] == 0.0 or (mt is not None and mt > lv['t'] - 120 and time.time() - lv['q'] > 30):
            t = time.time()
            s = _running_jobs()
            lv['q'] = t
            if s is not None:
                s.add(job)
                lv['live'], lv['t'] = s, t
        return lv['live'], lv['t']
    live = refresh()[0]
    if live is not None and len(live) > 1:  # 2026-11-27: a job killed at its time limit never runs the cleanup below
        for d in glob.glob(str(root / 'proc' / '_tmp' / '*_*')):
            if os.path.basename(d).split('_')[0] not in live:
                shutil.rmtree(d, ignore_errors=True)
    shm = Path(a.shm) / ('ghhproc_%s_%d' % (job, os.getpid()))
    shm.mkdir(parents=True, exist_ok=True)
    lf = open(logd / ('proc_%s_%s.jsonl' % (job, os.uname().nodename.split('.')[0])), 'a')

    def gen():
        # 2026-11-16: phase 1 keeps cloning while this job runs; re-read its records whenever the list is exhausted
        # (the first version only saw repositories cloned before the job started and then sat idle)
        batch = recs
        while time.time() < deadline:
            for r in batch:
                if time.time() > deadline:
                    return
                pd = root / 'proc' / r['key'][:2] / r['key']
                if (pd / 'done.json').exists():
                    continue
                fj = pd / 'failed.json'
                if a.retry_failed:  # 2026-11-30: only marked failures, at most 3 attempts in all
                    try:
                        if not fj.exists() or json.loads(fj.read_text()).get('attempts', 0) >= 3:
                            continue
                    except (OSError, ValueError):
                        continue
                elif fj.exists():
                    continue
                if _pclaim(cdir, r['key'], job, live, refresh):
                    yield (r, str(root), str(shm), a.limits_tag)
            batch = new_recs()
            if not batch:
                time.sleep(60)

    n = ok = 0
    try:
        with mp.get_context('fork').Pool(a.procs, maxtasksperchild=50) as pool:
            for st in pool.imap_unordered(process_one, gen()):
                n += 1; ok += st['ok']
                lf.write(json.dumps(st) + '\n'); lf.flush()
    finally:
        shutil.rmtree(shm, ignore_errors=True)
        for d in glob.glob(str(root / 'proc' / '_tmp' / ('%s_*' % job))):
            shutil.rmtree(d, ignore_errors=True)
    print(json.dumps(dict(t=now(), event='process_end', job=job, done=n, ok=ok, candidates=len(seen))), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('worker'); w.add_argument('--out', required=True); w.add_argument('--repo', required=True)
    w.add_argument('--branch', required=True); w.add_argument('--limits-tag', default='v1')
    d = sub.add_parser('driver'); d.add_argument('--out', required=True); d.add_argument('--list', required=True)
    d.add_argument('--conc', type=int, default=3); d.add_argument('--gap', type=float, default=1.0)
    d.add_argument('--deadline-min', type=float, default=600); d.add_argument('--limits-tag', default='v1')
    s = sub.add_parser('sample'); s.add_argument('--ghf', required=True); s.add_argument('--tiers', default='t1000,t200,t50,t10')
    s.add_argument('--per-tier', type=int, default=250); s.add_argument('--seed', type=int, default=20261115)
    s.add_argument('--out', required=True)
    f = sub.add_parser('fetch'); f.add_argument('--out', required=True); f.add_argument('--repo', required=True)
    f.add_argument('--branch', required=True)
    f.add_argument('--shallow', action='store_true'); f.add_argument('--size-kb', type=int, default=None)
    f.add_argument('--raw', action='store_true')
    fd = sub.add_parser('fdriver'); fd.add_argument('--out', required=True); fd.add_argument('--list', required=True)
    fd.add_argument('--conc', type=int, default=3); fd.add_argument('--gap', type=float, default=0.3)
    fd.add_argument('--run-tag', default='')
    fd.add_argument('--cpu-exit', type=float, default=520)  # 2026-11-30: 400 -> 520; with GAP 0.03 the driver hit 400 s every 1.5-2.5 h and each drain + restart cost ~10 min of a host (login per-process kill is 600 s)
    fd.add_argument('--shallow', action='store_true')
    la = sub.add_parser('listall'); la.add_argument('--ghf', required=True); la.add_argument('--tiers', default='t1000,t200,t50,t10')
    la.add_argument('--seed', type=int, default=20261116); la.add_argument('--out', required=True)
    pr = sub.add_parser('process'); pr.add_argument('--out', required=True); pr.add_argument('--procs', type=int, default=32)
    pr.add_argument('--minutes', type=float, default=20, help='stop taking new repositories after this many minutes')
    pr.add_argument('--shm', default='/dev/shm'); pr.add_argument('--salt', default='20261116'); pr.add_argument('--limits-tag', default='v1')
    pr.add_argument('--retry-failed', action='store_true', help='only repositories marked failed.json (MemoryError / timeout)')
    pr.add_argument('--timeout-mult', type=float, default=1.0, help='multiply GIT_TIMEOUT (git calls in this pass)')
    a = ap.parse_args()
    if a.cmd == 'worker':
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        print(json.dumps(worker(a)), flush=True)
    elif a.cmd == 'fetch':
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        print(json.dumps(fetch_worker(a)), flush=True)
    elif a.cmd == 'fdriver':
        fdriver(a)
    elif a.cmd == 'listall':
        listall(a)
    elif a.cmd == 'process':
        process(a)
    elif a.cmd == 'driver':
        driver(a)
    else:
        sample(a)


if __name__ == '__main__':
    main()

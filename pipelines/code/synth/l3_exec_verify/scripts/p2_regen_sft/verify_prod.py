#!/usr/bin/env python3
"""Claude 2026-10-18. L3 test-repair production verification and export (pilot_v1 protocol + a reached-assertion
witness). Claims gen shards marked gen_<k>.done, executes in the existing sandbox (code_eval/l3_verify.check:
own process group, RLIMIT_CPU 10 s, AS 2 GiB, 20 s wall, python -I / g++ -std=c++17 -O2, temp in /dev/shm only),
and writes per shard:
  verify_<k>.rows.jsonl  every row: gates, execution status + error tails (Han 10-10: keep error details)
  sft_<k>.jsonl          tier A (new independent solution AND original solution pass) and tier B (new only), as SFT
                         rows: user = task, assistant = <think> reasoning </think> + Flash-Next answer
  orig_<k>.jsonl         tier C: original L3 sample (task + original solution, no reasoning) passing the repaired test
Gates for every tier: repaired test extracted from a stop-finished response; >= max(2, ceil(half)) of the original
asserts retained; the test does not (re)define the entry (py); py runs must report SLF_HITS >= max(2, ceil(half of
the static asserts)) -- an AST counter after every assert, printed at the very end of the test, so early exits or
never-called test functions cannot pass. Compute nodes only."""
import argparse, ast, json, math, os, re, socket, sys, time
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, '/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/code_eval')
from l3_verify import check

PROTOCOL = 'l3_testfix_v1: Flash-Next test repair (task + original test, never a solution), medium think; executed vs independent task-only solution and original solution'


def last_block(content):
    blocks = re.findall(r'```[^\n]*\n(.*?)```', content or '', re.S)
    return blocks[-1].strip('\n') if blocks else ''


def text_asserts(code, lang):
    pat = r'^\s*assert\b' if lang == 'py' else r'\bassert\s*\('
    return [l.strip() for l in code.splitlines() if re.search(pat, l)]


def defined_names(code):
    try:
        tree = ast.parse(code)
    except Exception:
        return None
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


class _Hit(ast.NodeTransformer):
    def visit_Assert(self, node):
        self.generic_visit(node)
        return [node, ast.Expr(ast.Call(func=ast.Name('_slf_hit', ast.Load()), args=[], keywords=[]))]


def instrument(test):
    """-> (instrumented source, static assert count) or (None, 0) if the test does not parse."""
    try:
        tree = ast.parse(test)
    except Exception:
        return None, 0
    n = sum(isinstance(x, ast.Assert) for x in ast.walk(tree))
    tree = ast.fix_missing_locations(_Hit().visit(tree))
    body = ast.unparse(tree)
    pre = "_slf_n = [0]\ndef _slf_hit():\n    _slf_n[0] += 1\n"
    post = "\nimport sys as _slf_sys\n_slf_sys.stderr.write('SLF_HITS=%d\\n' % _slf_n[0])\n"
    return pre + body + post, n


def hits(err):
    m = re.findall(r'SLF_HITS=(\d+)', err or '')
    return int(m[-1]) if m else -1


def job(args):
    tag, lang, sol, test = args
    return tag, check(dict(uuid=tag, lang=lang, file='testfix', solution=sol, test=test))


def process(d, k, procs):
    seeds = {}
    for l in open(f'{d}/seeds_{k}.jsonl'):
        s = json.loads(l)
        seeds.setdefault(s['id'], s)
    gen = {}
    for l in open(f'{d}/gen_{k}.jsonl'):
        try:
            g = json.loads(l)
        except Exception:
            continue
        if g.get('finish_reason') and g['id'] in seeds:
            gen[g['id']] = g
    rows, jobs = {}, []
    for i, g in gen.items():
        s = seeds[i]
        lang = s['lang']
        fixed = last_block(g['content']) if g['finish_reason'] == 'stop' else ''
        oa, fa = text_asserts(s['orig_test'], lang), text_asserts(fixed, lang)
        row = dict(id=i, lang=lang, finish=g['finish_reason'], has_block=bool(fixed), n_orig_assert=len(oa), n_fixed_assert=len(fa),
                   n_changed=len([x for x in fa if x not in set(oa)]), retained_ok=len(fa) >= max(2, math.ceil(0.5 * len(oa))))
        run_test = fixed
        if lang == 'py' and fixed:
            dn = defined_names(fixed)
            sn = (defined_names(s['orig_solution']) or set()) | (defined_names(s.get('new_solution') or '') or set())
            row['test_redefines'] = bool(dn and dn & sn)
            run_test, row['n_static_assert'] = instrument(fixed)
            if run_test is None:
                row['test_unparsable'] = True
        rows[i] = row
        if run_test:
            jobs.append((i + '|orig', lang, s['orig_solution'], run_test))
            if s.get('new_solution'):
                jobs.append((i + '|new', lang, s['new_solution'], run_test))
    with ProcessPoolExecutor(procs) as ex:
        for tag, r in ex.map(job, jobs, chunksize=4):
            i, which = tag.split('|')
            rows[i]['exec_' + which] = r['status']
            rows[i]['hits_' + which] = hits(r.get('err'))
            rows[i]['err_' + which] = (r.get('err') or '')[-1500:]
            rows[i]['out_' + which] = (r.get('out') or '')[-500:]

    def passed(row, which):
        if row.get('exec_' + which) != 'pass' or not row['retained_ok'] or row.get('test_redefines'):
            return False
        if row['lang'] == 'py':
            return row.get('hits_' + which, -1) >= max(2, math.ceil(0.5 * row.get('n_static_assert', 0)))
        return True
    n_sft = n_orig = 0
    with open(f'{d}/verify_{k}.rows.jsonl.tmp', 'w') as fr, open(f'{d}/sft_{k}.jsonl.tmp', 'w') as fs, open(f'{d}/orig_{k}.jsonl.tmp', 'w') as fo:
        for i, row in rows.items():
            s, g = seeds[i], gen[i]
            pn, po = passed(row, 'new'), passed(row, 'orig')
            row['tier'] = 'A' if pn and po else ('B' if pn else ('C' if po else None))
            fr.write(json.dumps(row, ensure_ascii=False) + '\n')
            fixed = last_block(g['content'])
            ver = {kk: row.get(kk) for kk in row if kk.startswith(('exec_', 'hits_', 'n_'))}
            prov = dict(protocol=PROTOCOL, seed_shard=k, testfix_head=g.get('head'), testfix_usage=g.get('usage'),
                        source_parquet=s['source_parquet'], row_group=s['row_group'], original_uuid=s['original_uuid'],
                        rewrite_attempt_id=s.get('new_attempt_id'), rewrite_uuid=s.get('new_uuid'))
            if pn:
                assistant = '<think>\n' + (s.get('new_reasoning') or '').strip('\n') + '\n</think>' + (s.get('new_content') or '')
                fs.write(json.dumps(dict(schema='SLF_L3_TESTFIX_SFT_V1', uuid=s.get('new_uuid'), original_uuid=s['original_uuid'],
                    lang=row['lang'], tier=row['tier'], mode='think', problem=s['task'],
                    messages=[dict(role='user', content=s['task']), dict(role='assistant', content=assistant)],
                    solution=s['new_solution'], repaired_test=fixed, original_test=s['orig_test'],
                    quality_level='execution-verified: independent task-only Flash-Next solution passes an independently repaired test'
                                  + (' that the original L3 solution also passes' if po else ''),
                    formal_correctness_proven=False, verification=ver, provenance=prov), ensure_ascii=False) + '\n')
                n_sft += 1
            if po:
                fo.write(json.dumps(dict(schema='SLF_L3_TESTFIX_ORIG_V1', original_uuid=s['original_uuid'], lang=row['lang'], tier=row['tier'],
                    problem=s['task'], solution=s['orig_solution'], repaired_test=fixed, original_test=s['orig_test'],
                    quality_level='execution-verified: original L3 solution passes the repaired test', verification=ver, provenance=prov),
                    ensure_ascii=False) + '\n')
                n_orig += 1
    for name in ('verify_%s.rows.jsonl', 'sft_%s.jsonl', 'orig_%s.jsonl'):
        os.replace(f'{d}/{name % k}.tmp', f'{d}/{name % k}')
    tiers = {}
    for r in rows.values():
        tiers[r['tier']] = tiers.get(r['tier'], 0) + 1
    summ = dict(shard=k, seeds=len(seeds), generated=len(gen), sft_rows=n_sft, orig_rows=n_orig, tiers={str(t): n for t, n in tiers.items()},
                host=socket.gethostname(), job=os.environ.get('SLURM_JOB_ID'), unix_time=time.time())
    json.dump(summ, open(f'{d}/verify_{k}.done.tmp', 'w'))
    os.replace(f'{d}/verify_{k}.done.tmp', f'{d}/verify_{k}.done')
    return summ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', required=True)
    ap.add_argument('--procs', type=int, default=12)
    ap.add_argument('--deadline-min', type=float, default=600)
    ap.add_argument('--stale-h', type=float, default=2.0)
    a = ap.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        raise SystemExit('compute nodes only')
    os.makedirs(f'{a.dir}/vclaims', exist_ok=True)
    t0 = time.time()
    while (time.time() - t0) / 60 < a.deadline_min:
        did = False
        for p in sorted(os.listdir(a.dir)):
            m = re.fullmatch(r'gen_(\d+)\.done', p)
            if not m:
                continue
            k = m.group(1)
            if os.path.exists(f'{a.dir}/verify_{k}.done'):
                continue
            c = f'{a.dir}/vclaims/{k}'
            try:
                fd = os.open(c, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f'{socket.gethostname()} {os.environ.get("SLURM_JOB_ID")} {time.time():.0f}\n'.encode())
                os.close(fd)
            except FileExistsError:
                if time.time() - os.path.getmtime(c) < a.stale_h * 3600:
                    continue
                os.utime(c)
            print(json.dumps(process(a.dir, k, a.procs)), flush=True)
            did = True
            if (time.time() - t0) / 60 >= a.deadline_min:
                break
        if not did:
            gl = f'{a.dir}/gen.log'
            if os.path.exists(gl) and 'GEN_PROD_EXIT' in open(gl).read()[-3000:]:
                pending = [p for p in os.listdir(a.dir) if re.fullmatch(r'gen_\d+\.done', p)
                           and not os.path.exists(f'{a.dir}/verify_{p[4:-5]}.done')]
                if not pending:
                    break
            time.sleep(120)
    print('VERIFY_WORKER_EXIT', flush=True)


if __name__ == '__main__':
    main()

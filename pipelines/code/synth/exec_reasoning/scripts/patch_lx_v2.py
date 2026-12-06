# Claude 623cf627 2026-11-28: make lx_pack_v2.py / lx_verify_v2.py from the unchanged 11-14 copies.
# pack: --exclude-units-dir (skip functions whose AST hash already appears in v1 units) and --group-suffix.
# verify: --group-suffix.
import sys
S = sys.argv[1]
p = open(S + "/lx_pack.py").read()
def rep(s, a, b):
    assert s.count(a) == 1, a
    return s.replace(a, b)
p = rep(p, '    ap.add_argument("--tok-sample", type=float, default=0.02)\n',
        '    ap.add_argument("--tok-sample", type=float, default=0.02)\n'
        '    ap.add_argument("--exclude-units-dir", action="append", default=[])\n'
        '    ap.add_argument("--group-suffix", default="")\n')
p = rep(p, '    seen = set()\n    stats = collections.Counter()\n',
        '    seen = set()\n    stats = collections.Counter()\n'
        '    global GROUPS, SYNTH_GROUP\n'
        '    GROUPS = {k: v + a.group_suffix for k, v in GROUPS.items()}\n'
        '    SYNTH_GROUP = SYNTH_GROUP + a.group_suffix\n'
        '    prior = set()\n'
        '    for xd in a.exclude_units_dir:\n'
        '        for xp in sorted(glob.glob(os.path.join(xd, "*.jsonl.gz"))):\n'
        '            with gzip.open(xp, "rt") as f:\n'
        '                for line in f:\n'
        '                    prior.add(json.loads(line)["func_hash"])\n'
        '    stats["prior_hashes"] = len(prior)\n'
        '    print("prior hashes from %s: %d" % (a.exclude_units_dir, len(prior)), flush=True)\n')
p = rep(p, '                if r["func_hash"] in seen:\n',
        '                if r["func_hash"] in prior:\n'
        '                    stats["functions_dup_prior"] += 1\n'
        '                    stats["functions_dup_prior_" + r["source"]] += 1\n'
        '                    continue\n'
        '                if r["func_hash"] in seen:\n')
open(S + "/lx_pack_v2.py", "w").write(p)
v = open(S + "/lx_verify.py").read()
v = rep(v, '    ap.add_argument("--prompts", required=True)\n',
        '    ap.add_argument("--prompts", required=True)\n    ap.add_argument("--group-suffix", default="")\n')
v = rep(v, '    for g in ("code_exec_out", "code_exec_in", "code_exec_trace", "code_exec_synth"):\n',
        '    for g in [x + a.group_suffix for x in ("code_exec_out", "code_exec_in", "code_exec_trace", "code_exec_synth")]:\n')
open(S + "/lx_verify_v2.py", "w").write(v)
print("ok")

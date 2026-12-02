#!/usr/bin/env python3
"""Build a local HTML dashboard for the GitHub code-data download (code-data session f92a5d38, 2026-11-17).
Gathers a light snapshot of cluster state over one ssh call, reads cached sizes/samples, renders dashboard.html.
usage: python3 dashboard.py            (gather live + render)
       python3 dashboard.py --render   (render only, from last gather.json)
"""
import html, json, subprocess, sys, time, datetime, os
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOSTS = ['login01', 'login02', 'login07', 'login05']  # 2026-11-28: tried in order (600 s each; the remote greps need minutes); login05 stalled
SSH_OPTS = ['ssh', '-n', '-o', 'ConnectTimeout=8', '-o', 'BatchMode=yes', '-o', 'ServerAliveInterval=15',
            '-o', 'ServerAliveCountMax=4']
SC = '/leonardo_scratch/large/userexternal/hwang004'
PY = '/leonardo_work/EUHPC_E07_125/ElliotVL/envs/veomni/bin/python -I'

REMOTE = r'''
SC=/leonardo_scratch/large/userexternal/hwang004
G=$SC/claude_codedl_20261031/ghf; H=$SC/claude_ghhist_20261115; A=$SC/claude_gharchive_20261115
echo "T $(date -u +%FT%TZ)"
cd $SC && cat claude_swh_20261115/eta_state/last_report.txt 2>/dev/null | sed 's/^/ETA /'  # 2026-11-18: written by each dl_eta run (check.sh); re-running it here timed out
timeout 150 grep -c '"ok": true' $G/fetch/*/done.jsonl 2>/dev/null | awk -F: '{n=split($1,a,"/"); printf "%s:%s ", a[n-1], $2; s+=$2} END {printf "\n"; print "SNAPTOT " s}' | sed '1s/^/SNAP /'
echo "GHCLONE $(timeout 150 grep -h -c '"ok": true' $H/full/run_*/done.jsonl 2>/dev/null | awk '{s+=$1} END {print s}')"
echo "GHPROC $(timeout 150 grep -h -c '"ok": true' $H/full/proc/logs/proc_*.jsonl 2>/dev/null | awk '{s+=$1} END {print s}')"
echo "BIGH $(grep -c '"ok": true' $G/fetch/bigh/done.jsonl 2>/dev/null || echo 0)"
echo "BIGF $(grep -c '"ok": true' $G/fetch/bigf/done.jsonl 2>/dev/null || echo 0)"
echo "THREADS $(ls $A/threads_all_v1/threads 2>/dev/null | grep -c parquet)"
echo "DEDUP $([ -f $A/dedup_all_v1/report.json ] && echo done || echo pending)"
echo "JOBS $(squeue -h -u hwang004 -o '%j:%T' 2>/dev/null | grep -E 'claude_(gha|ghh|head|repo|verify|extend|dl_ghf)' | tr '\n' ' ')"
echo "Q401 $(for h in login05 login02 login01 login07; do printf '%s:%s ' $h $(tail -500 $H/full/run_$h/done.jsonl 2>/dev/null | grep -c 'HTTP 401'); done)"
echo "DISK $(df -P /leonardo_scratch/large 2>/dev/null | tail -1 | awk '{print $3"/"$2}')"
cat $SC/claude_codedata_viz_20261116/sizes.txt 2>/dev/null | sed 's/^/SIZE /'
'''.replace('PYX', PY)


def gather():
    out = ''
    for h in HOSTS:
        try:
            out = subprocess.run(SSH_OPTS + ['hwang004@%s-ext.leonardo.cineca.it' % h, REMOTE], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=600).stdout.decode('utf-8', 'replace')
        except subprocess.TimeoutExpired:
            continue
        if 'GHCLONE' in out:
            break
    d = {'eta': [], 'snap': {}, 'sizes': {}, 'raw': out}
    for line in out.splitlines():
        if line.startswith('ETA '):
            d['eta'].append(line[4:])
        elif line.startswith('SIZE '):
            p = line[5:].split()
            if len(p) == 2:
                d['sizes'][p[0]] = int(p[1])
        elif line.startswith('SNAP '):
            for tok in line[5:].split():
                if ':' in tok:
                    k, v = tok.split(':'); d['snap'][k] = int(v)
        elif line.startswith('JOBS '):
            d['jobs'] = line[5:].strip()
        elif line.startswith('Q401 '):
            d['q401'] = line[5:].strip()
        elif line[:1].isalpha() and ' ' in line:
            k, _, v = line.partition(' ')
            d[k.lower()] = v.strip()
    return d


# static facts (updated by hand as milestones land; the counts above are live)
FACTS = dict(
    registry_union=527078235, swh_origins=411720732, ghhist_planned=1134340, ghhist_hist_list=520806,
    snap_planned=2682991, commits=255071006, commits_code=149311256, prs=60261229, prs_code=22449641,
    commit_diff_gb=1334.0, pr_diff_gb=378.0, diff_tokens_b=481, ghproc_at_facts=381868,
    hist_v2_commits=5180637339, hist_v2_median=2214,
    # GitHub Octoverse 2025 (2024-09..2025-08): 630M repositories, 395M public, ~1B commits pushed in 2025, 43.2M PRs merged/month
    gh_repos_total=630e6, gh_repos_public=395e6, gh_commits_2025=986e6, gh_pr_merged_month=43.2e6,
    swh_commits=5.95e9, swh_files=29.3e9, swh_gh_origins=409999987, s3_repos=224538251, ch_active=71251290,
    active_not_fetched=70551927, swh_only=236102128, snap_total_planned=4930000, all_pr_threads=557314234,
    all_issue_threads=200507030, cert_until='12-03 02:50Z',
    od_threads=87607569, od_pr_new=67924423, od_issue_new=19612666, od_events=357281257,
    all_threads=757821264, all_pr_new=516298471, all_issue_new=154889299,
    gha_events_all=2312834987, node_hours=119, gpu_node_hours=68,
)


def gb(n):
    n = float(n)
    return '%.0f GB' % (n / 1e9) if n < 1e12 else '%.2f TB' % (n / 1e12)


def e(x):
    return html.escape('' if x is None else str(x))


def bar(done, total, label=''):
    pct = min(100, 100 * done / total) if total else 0
    return ('<div class="bar"><div class="fill" style="width:%.1f%%"></div>'
            '<span>%s %s / %s (%.1f%%)</span></div>') % (pct, e(label), f'{done:,}', f'{total:,}', pct)


def main():
    render_only = '--render' in sys.argv
    gj = HERE / 'gather.json'
    if render_only and gj.exists():
        d = json.loads(gj.read_text())
    else:
        d = gather()
        gj.write_text(json.dumps(d))
    F = FACTS
    if not str(d.get('ghclone') or '').strip():  # 2026-11-19: count timed out -> sum the ghhist lines of dl_eta's report
        import re as _re
        d['ghclone'] = sum(int(m.group(1)) for ln in d.get('eta', []) for m in [_re.search(r'^ghhist.*?\s(\d+) /', ln)] if m)
    sz = d.get('sizes', {})
    snap = d.get('snap', {})
    now = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())
    eta = {}
    for ln in d.get('eta', []):
        if 'repos' in ln or 'days' in ln or 'TB' in ln:
            eta[ln.split('  ')[0].strip()[:40]] = ln
    # --- compose
    css = CSS
    cards = []
    def card(big, label, sub=''):
        return '<div class="card"><div class="big">%s</div><div class="lbl">%s</div><div class="sub">%s</div></div>' % (e(big), e(label), e(sub))
    snap_done = int(d.get('snaptot') or 0)
    cards.append(card(f'{F["registry_union"]/1e6:.0f}M', '总表仓库名', '官方公开 3.95 亿;总表另含已删除/改名前的旧名'))
    cards.append(card('49.5 TB', 'SWH 全图 ✓', 'commit/目录/仓库元数据,1795对象校验0坏'))
    cards.append(card('6.2 TB', '现成数据集 ✓', 'Locus/daVinci/AIDev/Gitee等9个,sha256全对'))
    cards.append(card(f'{int(d.get("ghproc") or 0):,}', 'ghhist 已解析仓库', f'{F["commits"]/1e6:.0f}M commit · {F["prs"]/1e6:.0f}M PR'))
    cards.append(card(f'{F["gha_events_all"]/1e9:.1f}B', 'GH Archive 事件 ✓', '2011–2026 全量 + OpenDigger'))
    cards.append(card(f'{snap_done:,}', '新快照仓库', f'目标 {F["snap_planned"]/1e6:.1f}M(含低星/0星)'))

    # inventory rows
    inv = [
        ('SWH 全图 (2026-06-04)', 'commit说明+目录树+仓库表(无文件正文)', gb(sz.get('SWH_graph', 49.52e12)), '4.37亿仓库/59.5亿commit', '✓ 完成'),
        ('现成数据集 (HF/MS/Zenodo)', 'Locus提交池/daVinci/AIDev/Gitee/MCMD等9个', gb(sz.get('HF_commit_PR_sets', 3.71e12) + sz.get('extra_sets', 2.49e12)), '—', '✓ 完成'),
        ('GH Archive 事件', 'PR/issue/review,2011–2026全量', gb(sz.get('gharchive_events', 0)), f'{F["gha_events_all"]/1e9:.1f}B 事件', '✓ 完成'),
        ('讨论串(OpenDigger)', 'PR/issue 线程,2026-09…11', gb(sz.get('ghhist_threads_od', 130e9)), f'{F["od_threads"]/1e6:.0f}M 线程(99.9%新)', '✓ 完成'),
        ('讨论串(全量GH Archive)', '2011–2026全部,2.31B事件', gb(sz.get('ghhist_threads_all', 278e9)), '7.58亿线程(PR 92.6%新/issue 77.2%新)', '✓ 完成'),
        ('新快照 HEAD (自抓)', '≥10星(完成)+低星/0星(进行)', gb(sz.get('snapshot_raw', 0) + sz.get('snapshot_shards', 0)), f'{snap_done:,} 仓库', '◐ 进行中'),
        ('超大仓库 HEAD', '>1GB仓库,只取≤100KB文件', gb(sz.get('ghhist_bigshallow', 705e9)), f'{int(d.get("bigh") or 0):,} 导出', '◐ 导出中'),
        ('commit/PR 历史 (ghhist)', '每仓库全部commit与PR的diff', gb(sz.get('ghhist_bare', 0)), f'{int(d.get("ghclone") or 0):,} clone / 目标 {F["ghhist_planned"]/1e6:.2f}M', '◐ 进行中'),
    ]
    invrows = ''.join('<tr><td><b>%s</b><br><span class=mut>%s</span></td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
        e(n), e(desc), e(size), e(cnt), e(st)) for n, desc, size, cnt, st in inv)

    # GitHub full scale vs ours
    def m(x):
        return f'{x/1e8:.2f} 亿' if x >= 1e8 else f'{x/1e4:,.0f} 万'
    scale = [
        ('仓库数', f'官方 {m(F["gh_repos_total"])}(其中公开 {m(F["gh_repos_public"])})',
         f'总表 {m(F["registry_union"])} 个名字:SWH {m(F["swh_gh_origins"])}、Stack v3 {m(F["s3_repos"])}、2025-08 后活跃 {m(F["ch_active"])}',
         '按名字已基本全覆盖。总表比公开数多,是因为含已删除和改名前的旧名'),
        ('当前代码(HEAD 快照)', f'约 {m(F["gh_repos_public"])} 个公开仓库',
         f'Stack v3 {m(F["s3_repos"])}(2025-08 版,已在训练组)+ 本轮新抓约 {m(F["snap_total_planned"])}(2026 版:≥10星 113 万已完成,低星/0星进行中)',
         f'缺:2025-08 后有更新但没新快照的约 {m(F["active_not_fetched"])};只在 SWH 里的 {m(F["swh_only"])} 多为老仓库或已删除,不做'),
        ('commit 历史', f'SWH 唯一 commit {F["swh_commits"]/1e8:.1f} 亿;官方 2025 年一年推送约 {F["gh_commits_2025"]/1e8:.1f} 亿',
         f'已解析 {F["ghproc_at_facts"]/1e4:.1f} 万仓库 → {F["commits"]/1e8:.2f} 亿 commit(改代码的 {F["commits_code"]/1e8:.2f} 亿)。计划共 165 万仓库:清单一 113 万 + 清单二 52 万(>1000 commit 的大仓库,元数据合计 {F["hist_v2_commits"]/1e8:.0f} 亿 commit)',
         f'现在约为 SWH 唯一 commit 的 {100*F["commits"]/F["swh_commits"]:.0f}%。清单二里镜像重复多,去重后增量会小得多'),
        ('PR', f'公开 PR 约 {m(F["all_pr_threads"])}(GH Archive 2011–2026);官方:2025 年月均合并 {F["gh_pr_merged_month"]/1e4:,.0f} 万',
         f'讨论/标题/正文:{m(F["all_pr_threads"])} 全部拼好({100*F["all_pr_new"]/F["all_pr_threads"]:.1f}% 是现有库没有的);带代码 diff 的:{F["prs"]/1e4:,.0f} 万(只在已抓历史的仓库里)',
         '讨论≈全量;diff 只限已抓历史的仓库'),
        ('issue', f'公开 issue 约 {m(F["all_issue_threads"])}(GH Archive)',
         f'全部拼好({100*F["all_issue_new"]/F["all_issue_threads"]:.1f}% 是新的)', '≈全量'),
        ('事件', 'GH Archive 2011–2026 全部公开事件', f'PR/issue/review 类 {F["gha_events_all"]/1e8:.1f} 亿条,全取',
         'GH Archive 本身缺 2026-06–08 和 10-27 之后的数据'),
        ('文件正文(全部历史版本)', f'SWH 唯一文件 {F["swh_files"]/1e8:.0f} 亿个(我们有哈希)', '只有快照 HEAD 的正文;历史改动以 diff 形式在 ghhist 里',
         '历史版本正文要 SWH 批量协议,你定了不做'),
        ('可训练 token', '—', '已在训练组约 2.2T;本轮处理完约 3.5–4.0T(含清单一历史)',
         '清单二历史、0星活跃仓库可再加,去重前数 T,但重复多;近似去重前有 ±30% 不确定'),
    ]
    scalerows = ''.join('<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td class=mut>%s</td></tr>' % tuple(e(x) for x in r) for r in scale)

    progress = ''.join('<div class=prog>%s</div>' % e(ln) for ln in d.get('eta', []) if ('repos' in ln or 'days' in ln or 'TB' in ln))

    jobs = d.get('jobs', '')
    q401 = d.get('q401', '')

    page = PAGE.format(css=css, now=now, cards=''.join(cards), invrows=invrows, scalerows=scalerows, cert_until=e(F['cert_until']), progress=progress or '(dl_eta 未取到)',
                       jobs=e(jobs) or '(无)', q401=e(q401),
                       commits=f'{F["commits"]:,}', commits_code=f'{F["commits_code"]:,}',
                       prs=f'{F["prs"]:,}', prs_code=f'{F["prs_code"]:,}',
                       diff_tokens=F['diff_tokens_b'], node_hours=F['node_hours'], gpu_node_hours=F['gpu_node_hours'],
                       disk=e(d.get('disk', '')), dedup=e(d.get('dedup', '')),
                       ghhist_hist=f'{F["ghhist_hist_list"]:,}')
    out = HERE / 'dashboard.html'
    out.write_text(page)
    print('wrote', out, len(page), 'at', now)


CSS = """
:root{--bg:#0f1117;--fg:#e8e6e1;--mut:#9a978f;--card:#1a1d27;--line:#2a2e3a;--acc:#6ea8fe;--ok:#4ade80;--warn:#fbbf24;--bar:#232838}
@media (prefers-color-scheme: light){:root{--bg:#f7f6f3;--fg:#1d1d1b;--mut:#6b6a66;--card:#fff;--line:#e6e3dc;--acc:#2f5d8a;--ok:#1f8a4c;--warn:#b45309;--bar:#eceae4}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:24px 18px 80px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:34px 0 12px;border-bottom:1px solid var(--line);padding-bottom:6px}
.sub0{color:var(--mut);margin:0 0 20px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .big{font-size:26px;font-weight:650;letter-spacing:-.5px}.card .lbl{font-size:13px;margin-top:2px}.card .sub{color:var(--mut);font-size:12px;margin-top:4px}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid var(--line);padding:9px 10px;text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:500}.mut{color:var(--mut);font-size:12px}
.prog{font-family:ui-monospace,Menlo,monospace;font-size:12.5px;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:7px 10px;margin:5px 0;white-space:pre;overflow-x:auto}
.note{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--acc);border-radius:8px;padding:10px 14px;margin:8px 0}
.note.warn{border-left-color:var(--warn)}.note.ok{border-left-color:var(--ok)}
ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
a{color:var(--acc)}code{background:var(--bar);padding:1px 5px;border-radius:4px;font-size:12.5px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:720px){.grid2{grid-template-columns:1fr}}
.kpi{font-size:20px;font-weight:600}
"""

PAGE = """<!doctype html><html lang=zh><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>GitHub 代码数据爬取总览</title><style>{css}</style></head><body><div class=wrap>
<h1>GitHub 代码数据爬取 · 总览</h1>
<p class=sub0>生成于 {now} · 页面每约 30 分钟自动刷新一次,刷新后重新打开即最新 · 所有下载在 Leonardo 集群上无人值守运行</p>

<div class=cards>{cards}</div>

<h2>① GitHub 全量 vs 我们有多少</h2>
<table><tr><th>维度</th><th>GitHub 全量</th><th>我们有</th><th>覆盖 / 缺口</th></tr>{scalerows}</table>
<p class=mut>官方数来自 GitHub Octoverse 2025(统计期 2024-09 至 2025-08);其余为我们实测。</p>

<h2>② 已爬完 / 在爬 的数据</h2>
<table><tr><th>数据</th><th>体量</th><th>条数</th><th>状态</th></tr>{invrows}</table>

<h2>③ 实时进度与 ETA</h2>
{progress}
<p class=mut>运行中的计算作业: {jobs}</p>
<p class=mut>ghhist clone 近 500 个的 401(GitHub 匿名限速)计数: {q401} — 全 0 即未触顶</p>

<h2>④ 能供训练的量(估)</h2>
<div class=grid2>
<div class=note><b>已入手(本轮新增,去重前)</b>
<ul>
<li>commit diff: {commits} 条(含代码 {commits_code})</li>
<li>PR diff: {prs} 条(含代码 {prs_code})</li>
<li>以上来自已解析的 38.2 万仓库(清单一 113 万的 34%),≈ <span class=kpi>{diff_tokens}B</span> token;清单一跑完约 0.9–1.0T(去重前)</li>
<li>快照 HEAD 文本、GH Archive/讨论串、Locus 等现成集另计</li>
</ul></div>
<div class=note><b>全盘估计</b>
<ul>
<li>已在训练组: 约 2.2T token(Stack v3 等)</li>
<li>本轮下载处理完后: 约 <span class=kpi>3.5–4.0T</span> token</li>
<li>再加 0星活跃 + Stack v3 历史(>1000 commit {ghhist_hist} 仓库): 可再上探</li>
<li>近似去重尚未做,数字有 ±30% 不确定</li>
</ul></div>
</div>

<h2>⑤ 花费</h2>
<p>GPU/计算节点作业(总表/拼接/查重/解析/校验等)合计 <b>约 {node_hours} 节点·时</b>,其中 GPU 节点约 {gpu_node_hours}。
对比项目总额度 2,497 万·时(已用 70%),<b>可忽略(~0.0005%)</b>。
登录节点上的抓取(git clone、快照、GH Archive、改名识别)<b>不计费</b>。scratch 占用 {disk}。</p>

<h2>⑥ 遇到的问题(均已修)</h2>
<ul>
<li><b>登录节点 THP</b>: 透明大页使内存分配耗在内核,合并慢 19×(493s→26s)。脚本开头关 THP 解决。</li>
<li><b>内存/CPU 上限</b>: 登录节点每进程 600s CPU、每用户 ~30GB;合并/拼接多次 OOM。改为分批流式 + 单线程 + 拆段保底。</li>
<li><b>GitHub 401 匿名限速</b>: 每出口 IP 每小时 ~3000 次 clone 为拐点。降到每台 10 路 + 自动退避 + 失败重排,401 清零。</li>
<li><b>字符串 2GB 溢出、改名重复、作业脚本返回码</b>等若干,逐一修复并本地回归测试。</li>
</ul>
<p class=mut>没有数据丢失;所有失败项都有自动重跑。详见账本 rl_distill_notes/claude_codex_sync.md。</p>

<h2>⑦ 需要你做的</h2>
<div class=note warn><b>证书(唯一必须)</b>: CINECA 证书约每 12 小时过期(当前有效到 {cert_until})。过期时集群照常跑,但我看不到也修不了。
过期后在<b>电脑浏览器</b>跑 <code>step ssh login hwang004 --provisioner cineca-hpc</code> 并完成登录即可。</div>
<div class=note ok><b>GitHub token ✓</b>: 11-17 起 ghhist clone 用 W-Hhan 账号的 token 认证,4 台合计每小时约 2.8 万(原来匿名约 8k),0 次限速。token 只存在集群 home 下 600 权限文件里。</div>
<p class=mut>已按你的决定执行: 现成集全下;SWH 老仓库正文不发协议邮件、不管;"能做尽量做" → 已排上 0星活跃(112万)和 Stack v3 历史(52万)。</p>

<h2>⑧ 数据怎么用</h2>
<ul>
<li><b>目录</b>: 快照 <code>ghf/raw|shards</code> · 历史 <code>claude_ghhist_20261115/full/proc</code> · 讨论串 <code>threads_*</code> · 总表 <code>claude_repo_registry_20261116</code>(按 owner/name 查任一仓库在哪些源)。</li>
<li><b>入库前必做</b>: 2026 年 GitHub 数据要过 E0c 留出集排除(留出仓库全丢 + 精确键/MinHash 近重),规则见交接文件第5节。抓取时不过滤,只在建 manifest 时过滤。</li>
<li><b>去重</b>: 讨论串已对 code_gh_prs/threads/v2pr 查重(99.9%是新的);快照做过精确去重,近似去重待做。</li>
<li><b>样例</b>: <a href="github_samples.html">github_samples.html</a> — 6 个随机仓库的快照文件/commit/PR/讨论串/总表记录全文。</li>
<li>转训练组(分词/去重/manifest)要与预训练数据会话对接,我不直接写 manifest。</li>
</ul>

<p class=mut style="margin-top:40px">账本 rl_distill_notes/claude_codex_sync.md · 交接 rl_distill_notes/claude_codedata_download_handoff_20261115.md</p>
</div></body></html>"""


if __name__ == '__main__':
    main()

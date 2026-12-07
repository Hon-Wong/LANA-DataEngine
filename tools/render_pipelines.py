#!/usr/bin/env python3
"""Render pipeline diagrams and the pipeline index from the machine-readable sources.

Sources (edit these, never the generated blocks):
  registry/pipelines.yaml               one row per pipeline (all domains, including ones without a directory yet)
  pipelines/<domain>/<stage>/<name>/pipeline.yaml   stages, counts and edges of one pipeline (format: docs/pipeline_spec.md)

Outputs:
  the block between "<!-- BEGIN GENERATED -->" and "<!-- END GENERATED -->" in each pipeline README.md
  docs/pipelines.md                     overview graph + table of every registered pipeline

usage: python3 tools/render_pipelines.py [--check]
--check: validate and exit 1 if any generated file is out of date (CI mode); writes nothing.
"""
import glob
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BEGIN, END = "<!-- BEGIN GENERATED -->", "<!-- END GENERATED -->"
KINDS = {"input", "pipeline", "step", "gate", "output", "mixture"}
LEVELS = {"L0", "L1", "L2", "L3", "L4", "L5"}
STATUS = {"planned", "active", "paused", "frozen", "superseded", "retired", "dormant"}
REQ_PIPE = ["id", "title", "domain", "stage", "owner", "status", "updated", "summary", "nodes", "edges"]
REQ_REG = ["id", "title", "domain", "stage", "owner", "status"]
REG_KEYS = set(REQ_REG) | {"scale", "dir", "roots", "updated", "verified"}
# top-level rule (POLICIES.md): every code answer row executed + checked by verifiable cases
VER = {"pass": "✅ pass", "partial": "⚠️ partial", "fail": "❌ fail", "n/a": "➖ n/a", "unaudited": "❔ unaudited"}
EXECUTED = {"all", "upstream", "sample", "none", "n/a"}
VER_REQUIRED_STAGES = {"synth", "post"}
REC_OK = {"coverage": {"all"}, "logs": {"full"}, "tests": {"stored", "in-row"}, "program": {"stored", "in-row"},
          "negative_control": {"stored", "n/a"}}
REC_FIELDS = {"path", "schema", "coverage", "program", "tests", "logs", "negative_control", "storage", "legacy"}
# project lead, 2026-12-06: outputs executed before the evidence rule keep their records as they are (legacy: true);
# every execution from that date on writes complete lana-verify-v1 records.
RECORDS_RULE_DATE = "2026-12-06"
# project lead, 2026-12-07: two teacher votes on statement and answer, both PASS. Legacy outputs were made before this rule.
VOTES_RULE_DATE = "2026-12-07"
VOTE_FIELDS = {"required", "coverage", "judge", "storage", "path"}


def vote_missing(v):
    """items of the two-vote rule that keep a declared pass from counting as pass"""
    if v["status"] != "pass" or (v.get("records") or {}).get("legacy") is True:
        return []
    x = v.get("votes")
    if isinstance(x, str) and x.startswith("n/a: ") and len(x) > 8:
        return []
    if not isinstance(x, dict):
        return ["no two-vote review"]
    miss = [] if isinstance(x.get("required"), int) and x["required"] >= 2 else [f"required={x.get('required')}"]
    miss += [f"coverage={x.get('coverage')}"] if x.get("coverage") != "all" else []
    miss += [f"storage={x.get('storage')}"] if x.get("storage") not in ("work", "hf") else []
    return miss


def vote_text(v):
    x = v.get("votes")
    if isinstance(x, dict):
        return "; ".join(f"{k} {x[k]}" for k in ("required", "coverage", "judge", "storage") if k in x) + (f"; `{x['path']}`" if x.get("path") else "")
    return x or (f"none (made before {VOTES_RULE_DATE})" if (v.get("records") or {}).get("legacy") else "none")


def rec_missing(v):
    """items that keep a declared pass from counting as pass (lana-verify-v1 evidence rule)"""
    if v["status"] != "pass":
        return []
    r = v.get("records")
    if not r:
        return ["per-row records not audited"]
    if r.get("legacy") is True:
        return []
    miss = [f"{k}={r.get(k)}" for k, ok in REC_OK.items() if r.get(k) not in ok]
    if r.get("storage") == "scratch":
        miss.append("storage=scratch")
    return miss


def eff_status(v):
    return "partial" if rec_missing(v) or vote_missing(v) else v["status"]
VER_NA_STAGES = {"acquire", "publish", "eval", "serve", "tools"}
STATUS_BADGE = {"active": "🟢 active", "frozen": "🔵 frozen", "paused": "🟡 paused", "planned": "⚪ planned",
                "superseded": "⚫ superseded", "retired": "⚫ retired", "dormant": "🟤 dormant"}
# light fills + dark text: readable on GitHub light and dark themes
CLASSDEF = """    classDef input fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef pipeline fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b,stroke-dasharray:4 3
    classDef L0 fill:#f8fafc,stroke:#94a3b8,color:#0f172a
    classDef L1 fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef L2 fill:#ccfbf1,stroke:#0d9488,color:#134e4a
    classDef L3 fill:#fef3c7,stroke:#d97706,color:#451a03
    classDef L4 fill:#ede9fe,stroke:#7c3aed,color:#2e1065
    classDef L5 fill:#ffe4e6,stroke:#e11d48,color:#4c0519
    classDef gate fill:#fff7ed,stroke:#ea580c,color:#431407,stroke-width:3px
    classDef output fill:#dcfce7,stroke:#16a34a,color:#052e16,stroke-width:2px
    classDef mixture fill:#fae8ff,stroke:#c026d3,color:#4a044e
    classDef dropped fill:#f5f5f5,stroke:#a3a3a3,color:#525252,stroke-dasharray:3 3"""
LEGEND = ("Legend: grey = input · dashed blue = another pipeline · step colour = processing level "
          "(L0 acquire, L1 normalize, L2 rules/dedup/decontam, L3 model filter/judge, L4 rewrite, L5 generate) · "
          "orange box with thick border = keep/drop gate · green cylinder = output dataset · pink = training mixture")


def esc(s):
    s = str(s)
    for a, b in (("&", "#amp;"), ('"', "#quot;"), ("<", "#lt;"), (">", "#gt;")):
        s = s.replace(a, b)
    return s


def node_id(s):
    return "n_" + "".join(c if c.isalnum() else "_" for c in s)


def load_yaml(p):
    with open(p) as f:
        return yaml.safe_load(f)


def validate_pipe(p, path, reg_ids, errs):
    for k in REQ_PIPE:
        if k not in p or p[k] in (None, "", []):
            errs.append(f"{path}: missing {k}")
    if p.get("status") not in STATUS:
        errs.append(f"{path}: status {p.get('status')!r} not in {sorted(STATUS)}")
    want = "pipelines/" + "/".join(p.get("id", "..").split(".", 2)).replace(".", "/") + "/pipeline.yaml"
    if os.path.relpath(path, ROOT) != want:
        errs.append(f"{path}: id {p.get('id')} implies {want}")
    if p.get("id") not in reg_ids:
        errs.append(f"{path}: id {p.get('id')} missing from registry/pipelines.yaml")
    ids = set()
    for n in p.get("nodes") or []:
        nid = n.get("id")
        if not nid or nid in ids:
            errs.append(f"{path}: node id missing or duplicated: {nid!r}")
        ids.add(nid)
        if n.get("kind") not in KINDS:
            errs.append(f"{path}: node {nid}: kind {n.get('kind')!r} not in {sorted(KINDS)}")
        if n.get("kind") in ("step", "gate") and n.get("level") not in LEVELS:
            errs.append(f"{path}: node {nid}: steps and gates need level L0..L5")
        if n.get("kind") in ("pipeline", "mixture") and n.get("ref") not in reg_ids:
            errs.append(f"{path}: node {nid}: ref {n.get('ref')!r} is not a registered pipeline id")
        if not n.get("label"):
            errs.append(f"{path}: node {nid}: missing label")
        sc = n.get("script")
        for s in ([sc] if isinstance(sc, str) else sc or []):
            if not os.path.exists(os.path.join(os.path.dirname(path), s)):
                errs.append(f"{path}: node {nid}: script {s} not found")
    outs = {n["id"] for n in p.get("nodes") or [] if n.get("kind") == "output" and not n.get("dropped")}
    ver = p.get("verification")
    if ver is None:
        if p.get("stage") in VER_REQUIRED_STAGES:
            errs.append(f"{path}: stage {p.get('stage')} needs a verification block (top-level rule, POLICIES.md)")
    else:
        got = set()
        for v in ver:
            if v.get("output") not in outs:
                errs.append(f"{path}: verification entry for unknown or dropped output {v.get('output')!r}")
            got.add(v.get("output"))
            if v.get("status") not in VER or v.get("status") == "unaudited":
                errs.append(f"{path}: verification {v.get('output')}: status must be pass/partial/fail/n/a")
            if v.get("executed") not in EXECUTED:
                errs.append(f"{path}: verification {v.get('output')}: executed must be one of {sorted(EXECUTED)}")
            if (v.get("records") or {}).get("legacy") not in (None, True):
                errs.append(f"{path}: verification {v.get('output')}: records.legacy must be true or absent")
            if v.get("records") is not None and set(v["records"]) - REC_FIELDS:
                errs.append(f"{path}: verification {v.get('output')}: unknown records keys {sorted(set(v['records']) - REC_FIELDS)}")
            if isinstance(v.get("votes"), dict) and set(v["votes"]) - VOTE_FIELDS or isinstance(v.get("votes"), str) and not v["votes"].startswith("n/a: "):
                errs.append(f"{path}: verification {v.get('output')}: votes must be a mapping with {sorted(VOTE_FIELDS)} or 'n/a: <reason>'")
            if not v.get("cases"):
                errs.append(f"{path}: verification {v.get('output')}: describe the cases (or why n/a)")
        if outs - got:
            errs.append(f"{path}: outputs without a verification entry: {sorted(outs - got)}")
    for e in p.get("edges") or []:
        if not isinstance(e, list) or len(e) not in (2, 3) or e[0] not in ids or e[1] not in ids:
            errs.append(f"{path}: bad edge {e!r} (need [from, to] or [from, to, label] with known node ids)")


def mermaid(p):
    out = ["```mermaid", '%%{init: {"flowchart": {"wrappingWidth": 330}}}%%', f"flowchart {p.get('direction', 'LR')}"]
    groups, order = {}, []
    for n in p["nodes"]:
        g = n.get("group")
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(n)

    def line(n):
        k = n["kind"]
        parts = [f"<b>{esc(n['label'])}</b>"]
        if n.get("count"):
            parts.append(esc(n["count"]))
        meta = [x for x in (n.get("level") if k in ("step", "gate") else None, n.get("tool")) if x]
        if meta:
            parts.append("<i>" + esc(" · ".join(meta)) + "</i>")
        t = "<br/>".join(parts)
        i = node_id(n["id"])
        shape = {"input": f'{i}(["{t}"])', "pipeline": f'{i}[["{t}"]]', "gate": f'{i}["{t}"]',
                 "output": f'{i}[("{t}")]', "mixture": f'{i}>"{t}"]'}.get(k, f'{i}["{t}"]')
        cls = "dropped" if n.get("dropped") else (n["level"] if k == "step" else k)
        return f"    {shape}:::{cls}"

    for gi, g in enumerate(order):
        if g is None:
            out += [line(n) for n in groups[g]]
        else:
            out.append(f'    subgraph g{gi}["{esc(g)}"]')
            out += ["  " + line(n) for n in groups[g]]
            out.append("    end")
    for e in p["edges"]:
        a, b = node_id(e[0]), node_id(e[1])
        out.append(f'    {a} -->|"{esc(e[2])}"| {b}' if len(e) == 3 else f"    {a} --> {b}")
    out.append(CLASSDEF)
    out.append("```")
    return "\n".join(out)


def ver_summary(p):
    ver = p.get("verification")
    if not ver:
        return None
    st = [eff_status(v) for v in ver]
    for s_ in ("fail", "partial", "pass"):
        if s_ in st:
            return s_
    return "n/a"


def ver_table(p):
    ver = p.get("verification")
    if not ver:
        return ""
    lab = {n["id"]: n["label"] for n in p["nodes"]}
    t = ["### Verification (top-level rule: executed + verifiable cases + two votes)", "",
         "Status counts as pass only when per-row records ([lana-verify-v1](../../../../docs/schemas/lana-verify-v1.md)) "
         "are complete: executed flag, tests, program, environment, exit code, full logs, every run's verdict, for all rows. "
         f"Outputs executed before {RECORDS_RULE_DATE} keep their records as they are (marked *legacy*); "
         "new executions write complete records. "
         f"From {VOTES_RULE_DATE} on, two independent teacher votes on statement and answer must also both pass.",
         "", "| Output | Status | Executed | Verifiable cases | Verifier negative control | Two votes | Per-row records | Gap |",
         "|---|---|---|---|---|---|---|---|"]
    for v in ver:
        cell = lambda x: str(x).replace("|", "/").replace("\n", " ") if x else "-"
        r = v.get("records")
        rec = (("*legacy*, executed before " + RECORDS_RULE_DATE + ": " if r.get("legacy") else "")
               + "; ".join(f"{k} {r[k]}" for k in ("coverage", "tests", "program", "logs", "negative_control", "storage")
                           if k in r) + (f"; `{r['path']}`" if r.get("path") else "")) if r else "not audited"
        gap = "; ".join(x for x in [v.get("gap"), ("records: " + ", ".join(rec_missing(v))) if rec_missing(v) else None,
                                     ("votes: " + ", ".join(vote_missing(v))) if vote_missing(v) else None] if x)
        t.append(f"| {cell(lab[v['output']])} | {VER[eff_status(v)]} | {v['executed']} | {cell(v['cases'])} | "
                 f"{cell(v.get('negative_control'))} | {cell(vote_text(v) if v['status'] != 'n/a' else None)} | {cell(rec)} | {cell(gap)} |")
    return "\n".join(t)


def header(p):
    outs = [n for n in p["nodes"] if n["kind"] == "output"]
    levels = sorted({n["level"] for n in p["nodes"] if n.get("level")})
    rows = [("Pipeline id", f"`{p['id']}`"), ("Status", STATUS_BADGE[p["status"]] + f" (updated {p['updated']})"),
            ("Owner", p["owner"]), ("Stage / levels", f"{p['stage']} / {', '.join(levels) or '-'}")]
    if p.get("targets"):
        rows.append(("Targets (abilities the data is for)", ", ".join(p["targets"])))
    if p.get("teacher"):
        rows.append(("Generator / judge models", p["teacher"]))
    vs = ver_summary(p)
    if vs:
        cnt = {}
        for v in p["verification"]:
            cnt[eff_status(v)] = cnt.get(eff_status(v), 0) + 1
        nleg = sum(1 for v in p["verification"] if (v.get("records") or {}).get("legacy"))
        rows.append(("Execution + case verification", VER[vs] + " (" + ", ".join(f"{k} {c}" for k, c in cnt.items())
                     + (f"; {nleg} with legacy records" if nleg else "") + ")"))
    if outs:
        rows.append(("Outputs", "<br>".join(f"{o['label']}" + (f" — {o['count']}" if o.get("count") else "")
                                            for o in outs)))
    t = ["| | |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows]
    return "\n".join(t)


def block(p):
    return "\n".join([BEGIN, "<!-- generated by tools/render_pipelines.py from pipeline.yaml; do not edit by hand -->",
                      "", f"> {p['summary'].strip()}", "", header(p), "", mermaid(p), "", f"<sub>{LEGEND}</sub>", "",
                      *([ver_table(p), ""] if p.get("verification") else []), END])


def render_readme(path, p):
    rp = os.path.join(os.path.dirname(path), "README.md")
    old = open(rp).read() if os.path.exists(rp) else f"# {p['title']}\n\n{BEGIN}\n{END}\n"
    if BEGIN not in old or END not in old:
        old = old.rstrip("\n") + f"\n\n{BEGIN}\n{END}\n"
        h, rest = old.split("\n", 1) if old.startswith("# ") else (f"# {p['title']}", old)
        old = h + "\n\n" + BEGIN + "\n" + END + "\n" + rest.replace(f"{BEGIN}\n{END}\n", "")
    a, rest = old.split(BEGIN, 1)
    _, b = rest.split(END, 1)
    return rp, a + block(p) + b


def index(reg, pipes):
    by_id = {p["id"]: (path, p) for path, p in pipes}
    out = ["# Pipeline index", "", "<!-- generated by tools/render_pipelines.py from registry/pipelines.yaml and "
           "pipelines/**/pipeline.yaml; do not edit by hand -->", "",
           "Every data pipeline of the LANA project is registered in `registry/pipelines.yaml`. Pipelines that have a "
           "directory carry a `pipeline.yaml` with their steps and counts; their README shows the diagram.", ""]
    # overview graph: pipelines with a directory, linked by pipeline refs and shared mixtures
    out += ["## Overview (pipelines with a diagram)", "", "```mermaid", "flowchart LR"]
    doms = {}
    for path, p in pipes:
        doms.setdefault((p["domain"], p["stage"]), []).append(p)
    for gi, ((d, s), ps) in enumerate(sorted(doms.items())):
        out.append(f'    subgraph d{gi}["{d} / {s}"]')
        for p in ps:
            out.append(f'        {node_id(p["id"])}["<b>{esc(p["title"])}</b><br/>{esc(STATUS_BADGE[p["status"]])}"]')
        out.append("    end")
    mixes, ext = {}, {}
    for path, p in pipes:
        for n in p["nodes"]:
            if n["kind"] == "pipeline":
                src = n["ref"]
                if src not in by_id:
                    ext[src] = 1
                out.append(f"    {node_id(src)} --> {node_id(p['id'])}")
            if n["kind"] == "mixture":
                mixes[n["ref"]] = 1
                out.append(f"    {node_id(p['id'])} --> {node_id('mix_' + n['ref'])}")
    reg_by = {r["id"]: r for r in reg}
    for src in ext:
        out.append(f'    {node_id(src)}["{esc(reg_by[src]["title"])}"]:::ext')
    for k in mixes:
        out.append(f'    {node_id("mix_" + k)}>"<b>{esc(reg_by[k]["title"])}</b>"]:::mixture')
    body = out[out.index("flowchart LR") + 1:]
    seen_l, uniq = set(), []
    for l in body:
        if l not in seen_l or not "-->" in l:
            uniq.append(l)
        seen_l.add(l)
    out = out[:out.index("flowchart LR") + 1] + uniq
    out += ["    classDef ext fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:4 3",
            "    classDef mixture fill:#fae8ff,stroke:#c026d3,color:#4a044e", "```", ""]
    # table
    out += ["## All registered pipelines", "",
            "Verified = the top-level rule in [POLICIES.md](../POLICIES.md): every code answer row executed and checked "
            "by verifiable cases (worst output of the pipeline; ➖ = not code answers; ❔ = not audited yet).", "",
            "| Domain | Stage | Pipeline | Owner | Status | Verified | Scale | Diagram |",
            "|---|---|---|---|---|---|---|---|"]
    for r in sorted(reg, key=lambda r: (r["domain"], r["stage"], r["id"])):
        if r["id"] in by_id:
            path = os.path.relpath(os.path.dirname(by_id[r["id"]][0]), os.path.join(ROOT, "docs"))
            link = f"[diagram]({path}/README.md)"
        elif r.get("dir"):
            link = f"[README](../{r['dir']}/README.md)"
        else:
            link = "-"
        if r["id"] in by_id and ver_summary(by_id[r["id"]][1]):
            vs = ver_summary(by_id[r["id"]][1])
        elif r.get("verified"):
            vs = r["verified"]
        else:
            vs = "n/a" if r["stage"] in VER_NA_STAGES else "unaudited"
        out.append(f"| {r['domain']} | {r['stage']} | {r['title'].replace('|', '/')} | {r['owner']} | "
                   f"{STATUS_BADGE.get(r['status'], r['status'])} | {VER.get(vs, vs)} | {r.get('scale') or '-'} | {link} |")
    out.append("")
    return "\n".join(out)


def main():
    check = "--check" in sys.argv
    errs = []
    reg = load_yaml(os.path.join(ROOT, "registry/pipelines.yaml")) or []
    seen = set()
    for r in reg:
        for k in REQ_REG:
            if not r.get(k):
                errs.append(f"registry/pipelines.yaml: {r.get('id')}: missing {k}")
        if r.get("status") not in STATUS:
            errs.append(f"registry/pipelines.yaml: {r.get('id')}: status {r.get('status')!r}")
        if r.get("verified") is not None and r["verified"] not in VER:
            errs.append(f"registry/pipelines.yaml: {r.get('id')}: verified must be one of {sorted(VER)}")
        extra = [k for k in r if k not in REG_KEYS or r[k] is None]
        if extra:  # catches flow-style rows broken by an unquoted comma
            errs.append(f"registry/pipelines.yaml: {r.get('id')}: unknown or empty keys {extra} (quote values with commas)")
        if r.get("id") in seen:
            errs.append(f"registry/pipelines.yaml: duplicate id {r.get('id')}")
        seen.add(r.get("id"))
    pipes = []
    for path in sorted(glob.glob(os.path.join(ROOT, "pipelines/**/pipeline.yaml"), recursive=True)):
        p = load_yaml(path)
        validate_pipe(p, path, seen, errs)
        pipes.append((path, p))
    for path, p in pipes:
        r = next((r for r in reg if r["id"] == p["id"]), None)
        if r and (r["status"] != p["status"] or r["owner"] != p["owner"]):
            errs.append(f"{path}: status/owner differ from registry row ({r['status']}/{r['owner']})")
    if errs:
        print("\n".join(errs), file=sys.stderr)
        sys.exit(1)
    files = [render_readme(path, p) for path, p in pipes]
    files.append((os.path.join(ROOT, "docs/pipelines.md"), index(reg, pipes)))
    stale = []
    for fp, txt in files:
        cur = open(fp).read() if os.path.exists(fp) else None
        if cur != txt:
            stale.append(os.path.relpath(fp, ROOT))
            if not check:
                with open(fp, "w") as f:
                    f.write(txt)
    if check and stale:
        print("out of date (run python3 tools/render_pipelines.py):\n  " + "\n  ".join(stale), file=sys.stderr)
        sys.exit(1)
    print(f"{len(pipes)} pipeline diagrams, {len(reg)} registered pipelines; "
          f"{'checked' if check else 'wrote'} {len(stale)} file(s)")


if __name__ == "__main__":
    main()

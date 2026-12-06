#!/usr/bin/env python3
"""Union of production generation files, one row per request id (Claude 623cf627, 2026-11-27). The frozen in-job clients
(gen_sK.jsonl) and the 7200 s-timeout clients (gen_sK_t7200.jsonl) worked on the same request files with separate outputs,
so an id can appear in both. Keeps the first status-ok row whose finish_reason is not "length" (else the first ok row);
skips unparsable lines (a client killed mid-write). Usage: dedupe_union.py OUT_JSONL IN_JSONL [IN_JSONL ...]"""
import json, sys

out, ins = sys.argv[1], sys.argv[2:]
best, order, stat = {}, [], {"lines": 0, "bad_json": 0, "not_ok": 0, "dup": 0}
for p in ins:
    for l in open(p):
        stat["lines"] += 1
        try:
            r = json.loads(l)
        except ValueError:
            stat["bad_json"] += 1; continue
        if r.get("status") != "ok":
            stat["not_ok"] += 1; continue
        i = r["id"]
        if i not in best:
            best[i] = r; order.append(i)
        else:
            stat["dup"] += 1
            if best[i].get("finish_reason") == "length" and r.get("finish_reason") != "length":
                best[i] = r
with open(out, "w") as f:
    for i in order:
        f.write(json.dumps(best[i]) + "\n")
stat["kept_ids"] = len(order)
print(json.dumps({"out": out, **stat}))

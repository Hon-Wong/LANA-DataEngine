"""Claude 2026-11-04: freeze Codex l3_retry2 published output (scratch, purge-exposed) to work, read-only, sha256-verified.
Source is only read. Every file listed in manifest.json (parquet + sft_16384/32768/65536 jsonl) is copied, hashed and compared
with the manifest sha256/bytes; manifest.json itself is copied verbatim and a path-rewritten copy is written beside it.
usage: python -I freeze_l3.py SRC DST RECEIPT"""
import hashlib, json, os, shutil, sys, time
SRC, DST, REC = sys.argv[1:4]
assert not os.path.exists(DST), f"{DST} exists"
m = json.load(open(os.path.join(SRC, "manifest.json")))
tmp = DST + ".tmp"
os.makedirs(tmp)
n = nb = 0; bad = []
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
for ent in m["files"]:
    for key, v in ent.items():
        src = v["path"]; rel = os.path.relpath(src, SRC); assert not rel.startswith(".."), src
        dst = os.path.join(tmp, rel); os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not os.path.exists(dst): shutil.copyfile(src, dst)
        s = sha(dst); b = os.path.getsize(dst)
        if s != v["sha256"] or b != v["bytes"]: bad.append({"path": rel, "sha": s, "want": v["sha256"], "bytes": b, "want_bytes": v["bytes"]})
        n += 1; nb += b
shutil.copyfile(os.path.join(SRC, "manifest.json"), os.path.join(tmp, "manifest_original.json"))
m2 = json.loads(json.dumps(m).replace(SRC.rstrip("/") + "/", DST.rstrip("/") + "/"))
json.dump(m2, open(os.path.join(tmp, "manifest.json"), "w"), indent=1)
if bad:
    json.dump({"status": "FAILED", "bad": bad[:50], "n_bad": len(bad)}, open(REC, "w"), indent=1); sys.exit(1)
for root, dirs, files in os.walk(tmp):
    for f in files: os.chmod(os.path.join(root, f), 0o444)
os.rename(tmp, DST)
for root, dirs, files in os.walk(DST):
    for d in dirs: os.chmod(os.path.join(root, d), 0o555)
os.chmod(DST, 0o555)
rec = {"status": "OK", "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "source": SRC, "dest": DST,
       "files_verified": n, "bytes": nb, "manifest_sha256": sha(os.path.join(SRC, "manifest.json")),
       "sft_rows": m.get("sft_rows"), "native_tokens": m.get("native_tokens"), "fullfit_cohorts": m.get("fullfit_cohorts"),
       "counts": m.get("counts"), "whole_l3_complete": m.get("whole_l3_complete"),
       "note": "Codex l3_retry2 fixed point since 2026-10-31T03:31Z; not in any training manifest; frozen read-only by Claude driver"}
json.dump(rec, open(REC, "w"), indent=1); print(json.dumps(rec))

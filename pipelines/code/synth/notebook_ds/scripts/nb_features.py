"""Per-notebook features for the code_notebook selection (Claude 623cf627, 2026-11-28)."""
import re

DS7 = ("numpy", "pandas", "scipy", "sklearn", "matplotlib", "torch", "tensorflow")  # DS-1000 libraries
DS_EXTRA = ("seaborn", "keras", "statsmodels", "plotly", "xgboost", "lightgbm")
IMP = re.compile(r"^\s*(?:import\s+([A-Za-z_][\w\.]*(?:\s*,\s*[A-Za-z_][\w\.]*)*)|from\s+([A-Za-z_][\w\.]*)\s+import\b)", re.M)
R_HINT = re.compile(r"^\s*(?:library\(|require\(|install\.packages\()|<-\s", re.M)
JULIA_HINT = re.compile(r"^\s*using\s+[A-Z]\w*", re.M)


def features(text):
    mods = set()
    for m in IMP.finditer(text):
        if m.group(1):
            for part in m.group(1).split(","):
                mods.add(part.strip().split(".")[0])
        else:
            mods.add(m.group(2).split(".")[0])
    lines = text.split("\n")
    n_code = n_md = n_magic = 0
    maxlen = 0
    for l in lines:
        s = l.strip()
        maxlen = max(maxlen, len(l))
        if not s:
            continue
        if s.startswith("#"):
            n_md += 1
        elif s.startswith("%") or s.startswith("!"):
            n_magic += 1
        else:
            n_code += 1
    nonempty = n_code + n_md + n_magic
    return {
        "chars": len(text), "lines": len(lines), "code": n_code, "md": n_md, "magic": n_magic,
        "md_share": (n_md / nonempty) if nonempty else 0.0, "maxlen": maxlen,
        "ds7": sorted(m for m in mods if m in DS7), "ds_extra": sorted(m for m in mods if m in DS_EXTRA),
        "n_mods": len(mods), "r_hint": len(R_HINT.findall(text)), "julia_hint": len(JULIA_HINT.findall(text)),
    }


def keep(f):
    """Pre-registered rule (2026-11-28) — returns (ok, reason)."""
    if f["r_hint"] >= 3 or f["julia_hint"] >= 3:
        return False, "not_python"
    if not f["ds7"]:
        return False, "no_ds7_import"
    if f["chars"] < 1500:
        return False, "short"
    if f["chars"] > 50000:
        return False, "long"
    if f["code"] < 20:
        return False, "few_code_lines"
    if f["maxlen"] > 1000:
        return False, "long_line"
    if f["md_share"] < 0.05:
        return False, "no_explanation"
    if f["md_share"] > 0.6:
        return False, "mostly_prose"
    return True, "keep"

#!/usr/bin/env python3
"""Translation factory stage A5 (Claude 623cf627, 2026-11-30): statement hygiene. The problem statement becomes the comment /
Markdown text of every rendered document, so conversational KodCode requests ("Can you help me ...", "I'm trying ...", "Here is my
code ... does not work", "Thank you!") are dropped. Example explanations ("### Explanation", "Step 1:") are kept.\nv3: stdin/stdout competitive-programming statements are dropped (precision first; v2 bridged them).
usage: xl_junk.py OUT_KEEP KEEP_NAMES_CSV PROBLEMS_GLOB [PROBLEMS_GLOB ...]  -> OUT_KEEP (kept names), OUT_KEEP.json (counts)"""
import collections, glob, json, re, sys

JUNK = re.compile(r"(here is my (code|solution|attempt)|is (the|my) (solution|code) correct|do you want me to|would you like me to|"
                  r"can you help|could you help|please help|i need help|help me (to )?(write|solve|come up|with|understand|fix|create|design|"
                  r"generat|implement|build|make)|what is wrong with|my code (is|does|doesn|isn)|i('m| am) (getting|trying|stuck|not sure|a beginner)|"
                  r"let me know if|feel free to|hope this helps|thanks? (you|in advance)|\bchatgpt\b|as an ai|^\s*(sure|certainly)[,!]|"
                  r"here('s| is) (a|an|the) (python |)(solution|implementation|function|code)|### solution|i would appreciate|"
                  r"does not work as expected|doesn't work as expected)", re.I | re.M)
# v2 (2026-11-30): competitive-programming statements written for stdin/stdout ("The first line contains n ...", "Print a single
# integer") do not match the function signature of the rendered documents. They are the hardest problems, so they are kept and
# counted here; xl_render.py appends a bridging sentence to them (imports STDIN from this file).
STDIN = re.compile(r"(the first line (of (the )?input )?(contains|consists|has|will contain|is)|each of the (next|following) \w+ lines|"
                   r"the (next|following) \w+ lines (contain|each)|the second line (of (the )?input )?(contains|consists|has)|"
                   r"^\s*[-*]?\s*print (a|an|the|one|single|exactly|out|each|\"|')|"
                   r"read(s)? (it )?from (the )?(standard )?input|from stdin|to stdout|standard output|-{3,}\s*input\s*-{3,}|"
                   r"input is given from|input format\b|output format\b|^\s*sample input\s*\d*\s*:?\s*$\n+\s*\d+\s*$)", re.I | re.M)


def main():
    out, keep_csv, globs = sys.argv[1], sys.argv[2], sys.argv[3:]
    keep = set(x.strip() for f in keep_csv.split(",") for x in open(f) if x.strip())
    st, kept = collections.Counter(), []
    for g in globs:
        for pj in sorted(glob.glob(g)):
            for l in open(pj):
                p = json.loads(l); nm = p["file"][:-3]
                if nm not in keep:
                    continue
                m = JUNK.search(p["doc"])
                if m:
                    st["junk"] += 1; st["junk:" + re.sub(r"\s+", " ", m.group(1).lower())[:24]] += 1
                    continue
                m = STDIN.search(p["doc"])
                if m:  # v3: dropped (Han 2026-11-30 「数据一定保精度 召回少点都行」)
                    st["stdin"] += 1; st["stdin:" + re.sub(r"\s+", " ", m.group(1).lower())[:24]] += 1
                    continue
                kept.append(nm)
    st["in"] = len(keep); st["kept"] = len(kept); st["missing_problem_row"] = len(keep) - len(kept) - st["junk"] - st["stdin"]
    open(out, "w").write("".join(n + "\n" for n in sorted(kept)))
    json.dump(dict(sorted(st.items(), key=lambda kv: -kv[1])), open(out + ".json", "w"), indent=1)
    print(json.dumps({k: st[k] for k in ("in", "junk", "stdin", "kept", "missing_problem_row")}))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""web_code gold-set labelling client (code-data session f92a5d38, 2026-11-28). Sends every page of labels/input.jsonl
to the Flash-Next fleet (thinking off, temperature 0), parses the JSON answer, appends labels/labels.jsonl (resumable:
ids already labelled are skipped). stdlib only."""
import argparse, concurrent.futures as cf, glob, json, os, re, threading, time, urllib.request

W = '/leonardo_scratch/large/userexternal/hwang004/claude_webcode_20261127'
PROMPT = """You label web pages for a pretraining dataset of programming-related web text. The page below was extracted \
from HTML to markdown; code blocks are fenced with ```. The page may be in any natural language.

Return ONLY a JSON object with these keys:
- "code_related": 0-3. 0 = not about programming or software; 1 = mostly about something else (shop, news, \
entertainment, general topics) even if a technical term or snippet appears; 2 = about software, programming, IT \
operations or computing, but with little or no real code; 3 = primarily programming content with meaningful code, \
commands or configuration (tutorial, documentation, API reference, Q&A, code listing, technical blog).
- "has_real_code": true if the page contains source code, shell commands or configuration written for humans to read \
or use; false if the only code-like parts are embed widgets, tracking or badge snippets, boilerplate, data dumps, \
error stack traces of a broken page, or prose formatted as code.
- "quality": 0-3, how useful the page is for learning to program (0 = useless, 3 = excellent).
- "page_type": one of "tutorial", "api_docs", "qa_forum", "blog", "mailing_list", "code_listing", "package_page", \
"product", "news", "reference", "other".

PAGE:
{page}"""


def ask(base, page, timeout=300):
    body = dict(model='teacher', temperature=0.0, max_tokens=120,
                messages=[dict(role='user', content=PROMPT.format(page=page))],
                chat_template_kwargs=dict(enable_thinking=False))
    req = urllib.request.Request(base.rstrip('/') + '/chat/completions', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        msg = json.loads(r.read())['choices'][0]['message']
    txt = msg.get('content') or ''
    m = re.search(r'\{.*\}', txt, re.S)
    return json.loads(m.group(0)) if m else dict(parse_error=txt[:300])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fleet', required=True); ap.add_argument('--conc', type=int, default=192)
    ap.add_argument('--input', default=W + '/labels/input.jsonl'); ap.add_argument('--output', default=W + '/labels/labels.jsonl')
    a = ap.parse_args()
    bases = [json.load(open(f))['base_url'] for f in sorted(glob.glob(a.fleet + '/instances/*.json'))]
    rows = [json.loads(l) for l in open(a.input)]
    out_f = a.output
    done = set()
    if os.path.exists(out_f):
        done = {json.loads(l)['id'] for l in open(out_f)}
    todo = [r for r in rows if r['id'] not in done]
    lock = threading.Lock(); fo = open(out_f, 'a'); t0 = time.time(); n = [0, 0]

    def work(i, r):
        base = bases[i % len(bases)]
        for k in range(3):
            try:
                lab = ask(base, r['text'])
                break
            except Exception as e:
                lab = dict(error=str(e)[:200]); time.sleep(5)
        rec = dict(id=r['id'], stratum=r['stratum'], url=r['url'], rule=r.get('rule'), score=r.get('score'), crawl=r.get('crawl'), label=lab)
        with lock:
            fo.write(json.dumps(rec, ensure_ascii=False) + '\n'); fo.flush()
            n[0] += 1; n[1] += 'code_related' not in lab
            if n[0] % 200 == 0:
                print(json.dumps(dict(done=n[0], bad=n[1], sec=round(time.time() - t0))), flush=True)

    with cf.ThreadPoolExecutor(a.conc) as ex:
        list(ex.map(lambda x: work(*x), enumerate(todo)))
    print(json.dumps(dict(event='label_end', done=n[0], bad=n[1], instances=len(bases), sec=round(time.time() - t0))), flush=True)


if __name__ == '__main__':
    main()

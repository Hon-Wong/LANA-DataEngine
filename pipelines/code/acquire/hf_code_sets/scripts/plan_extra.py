"""Plan files of Hugging Face, ModelScope and Zenodo datasets for swhdl.py's driver (code-data session f92a5d38, 2026-11-16).

usage: plan_extra.py --out ROOT SRC [SRC ...]     SRC = hf:<owner/name> | ms:<owner/name> | zenodo:<record id>
Writes ROOT/plan.jsonl (refuses to overwrite) with one item per file: key, size, url, group (hf / ms / zenodo), etag and,
where the source publishes one, a checksum for later verification (sha256 for HF LFS files and ModelScope, md5 for
Zenodo). Anonymous public APIs only; no credentials.
"""
import argparse, json, sys, time, urllib.parse, urllib.request
from pathlib import Path

UA = {'User-Agent': 'dataset-mirror'}


def get(url):
    for i in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read(), r.headers
        except Exception as e:
            if i == 4:
                raise
            time.sleep(5 * (i + 1))


def hf(repo):
    import re
    out, url = [], 'https://huggingface.co/api/datasets/%s/tree/main?recursive=true&expand=true' % repo
    while url:
        body, hdr = get(url)
        for e in json.loads(body.decode()):
            if e.get('type') != 'file':
                continue
            lfs = e.get('lfs') or {}
            out.append(dict(key='hf/%s/%s' % (repo, e['path']), size=int(lfs.get('size', e.get('size'))), etag=e.get('oid'),
                            sha256=lfs.get('oid'), last_modified=(e.get('lastCommit') or {}).get('date'), group='hf',
                            url='https://huggingface.co/datasets/%s/resolve/main/%s' % (repo, urllib.parse.quote(e['path']))))
        m = re.search(r'<([^>]+)>;\s*rel="next"', hdr.get('Link', '') or '')
        url = m.group(1) if m else None
    return out


def ms(repo):
    out, page = [], 1
    while True:
        body, _ = get('https://modelscope.cn/api/v1/datasets/%s/repo/tree?Revision=master&Root=&Recursive=True'
                      '&PageNumber=%d&PageSize=500' % (repo, page))
        d = json.loads(body.decode())
        if d.get('Code') != 200:
            sys.exit('modelscope %s: %s' % (repo, d.get('Message')))
        files = d['Data']['Files']
        for f in files:
            if f.get('Type') != 'blob':
                continue
            out.append(dict(key='ms/%s/%s' % (repo, f['Path']), size=int(f['Size']), etag=f.get('Revision') or None,
                            sha256=f.get('Sha256') or None, last_modified=f.get('CommittedDate'), group='ms',
                            url='https://modelscope.cn/api/v1/datasets/%s/repo?Revision=master&FilePath=%s'
                                % (repo, urllib.parse.quote(f['Path']))))
        if len(files) < 500:
            break
        page += 1
    return out


def zenodo(rid):
    body, _ = get('https://zenodo.org/api/records/%s' % rid)
    d = json.loads(body.decode())
    out = []
    for f in d['files']:
        ck = f.get('checksum') or ''
        out.append(dict(key='zenodo/%s/%s' % (rid, f['key']), size=int(f['size']), etag=ck, last_modified=d.get('updated'),
                        md5=ck[4:] if ck.startswith('md5:') else None, group='zenodo', url=f['links']['self']))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('src', nargs='+')
    a = ap.parse_args()
    p = Path(a.out) / 'plan.jsonl'
    if p.exists():
        sys.exit('refusing to overwrite %s' % p)
    items, keys = [], set()
    for s in a.src:
        kind, name = s.split(':', 1)
        got = dict(hf=hf, ms=ms, zenodo=zenodo)[kind](name)
        print(json.dumps(dict(src=s, files=len(got), bytes=sum(i['size'] for i in got))), flush=True)
        for it in got:
            if it['key'] in keys:
                sys.exit('duplicate key %s' % it['key'])
            keys.add(it['key'])
        items += got
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(''.join(json.dumps(it) + '\n' for it in items))
    print(json.dumps(dict(objects=len(items), bytes=sum(i['size'] for i in items))))


if __name__ == '__main__':
    main()

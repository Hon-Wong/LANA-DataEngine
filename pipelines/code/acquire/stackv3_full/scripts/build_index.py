#!/usr/bin/env python3
"""Index export of the Stack v3 full scratch copy before the scratch purge (code-data session f92a5d38, 2026-11-27).

Han 2026-11-27: "你先给索引吧，做法再讨论" -- export the index first; how to filter is decided later.

Source: <S>/metadata/*.parquet (4096 parts, one row per repository with a nested `files` list) and
        <S>/contents/language=<L>/*.parquet (46,517 parts: content_id, content, size_bytes, dedup_cluster, repo_ids).
Output: <out>/files/<part>.parquet     one row per file entry: repository columns (repo_id, repo_path, commit_id,
                                       num_files and every github_metadata field) + every file field. Lossless:
                                       repositories with no files keep one row with null file fields.
        <out>/contents/<L dir>/<part>  every contents column except `content`, plus language, src (path relative to
                                       <S>/contents) and row (row number inside that part), so any blob can be fetched
                                       again from the same part on Hugging Face.
Resumable: existing outputs are skipped; tasks are taken with O_EXCL claims in <out>/claims_<job>; each output is
written to <dst>.tmp.<pid> and renamed. Reads only; nothing in <S> is modified. No node /tmp is used.
"""
import argparse, glob, json, os, socket, sys, time
import multiprocessing as mp

S = '/leonardo_scratch/large/userexternal/hwang004/lana/stack_v3_full_20261020/files'


def task_list():
    t = [('files', f) for f in sorted(glob.glob(S + '/metadata/*.parquet'))]
    for d in sorted(os.listdir(S + '/contents')):
        for f in sorted(os.listdir(os.path.join(S, 'contents', d))):
            if f.endswith('.parquet'):
                t.append(('contents', os.path.join(d, f)))
    return t


def dst_of(out, kind, rel):
    return os.path.join(out, 'files', os.path.basename(rel)) if kind == 'files' else os.path.join(out, 'contents', rel)


def do_files(src, dst):
    import pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc
    pf = pq.ParquetFile(src)
    w, rows, repos = None, 0, 0
    tmp = dst + '.tmp.%d' % os.getpid()
    try:
        for g in range(pf.num_row_groups):
            t = pf.read_row_group(g)
            repos += t.num_rows
            files = t.column('files').combine_chunks()
            gm = t.column('github_metadata').combine_chunks()
            parent = pc.list_parent_indices(files)
            flat = pc.list_flatten(files)
            rep_cols = [('repo_id', t.column('repo_id').combine_chunks()), ('repo_path', t.column('repo_path').combine_chunks()),
                        ('commit_id', t.column('commit_id').combine_chunks()), ('num_files', t.column('num_files').combine_chunks())]
            rep_cols += [(f.name, pc.struct_field(gm, f.name)) for f in gm.type]
            file_cols = [(f.name, pc.struct_field(flat, f.name)) for f in flat.type]
            names = [n for n, _ in rep_cols] + [n for n, _ in file_cols]
            assert len(set(names)) == len(names), names
            out = pa.table([pc.take(a, parent) for _, a in rep_cols] + [a for _, a in file_cols], names=names)
            empty = pc.indices_nonzero(pc.equal(pc.list_value_length(files).fill_null(0), 0))
            if len(empty):  # lossless: repositories without file entries keep one row
                ne = len(empty)
                extra = pa.table([pc.take(a, empty) for _, a in rep_cols] + [pa.nulls(ne, a.type) for _, a in file_cols], names=names)
                out = pa.concat_tables([out, extra])
            if w is None:
                w = pq.ParquetWriter(tmp, out.schema, compression='zstd', compression_level=3)
            w.write_table(out, row_group_size=1 << 20)
            rows += out.num_rows
        if w is None:
            raise RuntimeError('no row groups in ' + src)
        w.close(); w = None
        os.replace(tmp, dst)
    finally:
        if w is not None:
            w.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    return dict(rows=rows, repos=repos)


def do_contents(src, dst, rel):
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq
    pf = pq.ParquetFile(src)
    cols = [c for c in pf.schema_arrow.names if c != 'content']
    t = pf.read(columns=cols)
    n = t.num_rows
    lang = rel.split('/', 1)[0].split('=', 1)[1]
    const = lambda v: pa.DictionaryArray.from_arrays(pa.array(np.zeros(n, dtype=np.int32)), pa.array([v]))
    t = t.append_column('language', const(lang)).append_column('src', const(rel))
    t = t.append_column('row', pa.array(np.arange(n, dtype=np.int32)))
    tmp = dst + '.tmp.%d' % os.getpid()
    try:
        pq.write_table(t, tmp, compression='zstd', compression_level=3, row_group_size=1 << 20)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dict(rows=n, src_rows=pf.metadata.num_rows)


def work(arg):
    i, kind, rel, out, cdir = arg
    dst = dst_of(out, kind, rel)
    if os.path.exists(dst):
        return None
    try:
        fd = os.open(os.path.join(cdir, str(i)), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.close(fd)
    except FileExistsError:
        return None
    t0 = time.time()
    src = os.path.join(S, 'metadata', os.path.basename(rel)) if kind == 'files' else os.path.join(S, 'contents', rel)
    st = dict(i=i, kind=kind, rel=rel, host=socket.gethostname().split('.')[0], t=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        st.update(do_files(src, dst) if kind == 'files' else do_contents(src, dst, rel))
        st['ok'] = True
        st['bytes_out'] = os.path.getsize(dst)
    except Exception as e:  # logged; the claim stays, a later job (new claims dir) retries it
        st['ok'] = False
        st['error'] = '%s: %s' % (type(e).__name__, str(e)[:300])
    st['bytes_in'] = os.path.getsize(src)
    st['sec'] = round(time.time() - t0, 1)
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--procs', type=int, default=30)
    ap.add_argument('--limit', type=int, default=0, help='only the first N tasks of each kind (test)')
    a = ap.parse_args()
    job = os.environ.get('SLURM_JOB_ID') or 'local%d' % os.getpid()
    # RUN_TAG: concurrent jobs of one run share the claims dir; a later run (new tag) retries what an aborted run claimed
    cdir = os.path.join(a.out, 'claims_' + (os.environ.get('RUN_TAG') or job))
    logd = os.path.join(a.out, 'logs')
    for d in (cdir, logd, os.path.join(a.out, 'files'), os.path.join(a.out, 'contents')):
        os.makedirs(d, exist_ok=True)
    tasks = task_list()
    if a.limit:
        tasks = [x for x in tasks if x[0] == 'files'][:a.limit] + [x for x in tasks if x[0] == 'contents'][:a.limit]
    args = [(i, k, r, a.out, cdir) for i, (k, r) in enumerate(tasks)]  # metadata parts (largest) first
    host = socket.gethostname().split('.')[0]
    lf = open(os.path.join(logd, '%s_%s.jsonl' % (job, host)), 'a')
    n = ok = 0
    with mp.get_context('fork').Pool(a.procs, maxtasksperchild=200) as pool:
        for st in pool.imap_unordered(work, args, chunksize=1):
            if st is None:
                continue
            n += 1; ok += st['ok']
            lf.write(json.dumps(st) + '\n'); lf.flush()
    print(json.dumps(dict(event='end', job=job, host=host, tasks=len(tasks), done=n, ok=ok)), flush=True)


if __name__ == '__main__':
    main()

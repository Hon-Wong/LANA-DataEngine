#!/usr/bin/env python3
"""Reconcile every original L3 row group with its completed execution outputs.

This publishes execution-filter inputs for later deduplication/test repair. It
does not call original-test passes SFT admissions or semantic correctness.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import time
import pyarrow.parquet as pq

INPUT = Path('/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code/data/UltraData-Code-L3')
CLAUDE = Path('/leonardo_scratch/large/userexternal/hwang004/data/UltraData-Code-L3-verified')
CODEX = Path('/leonardo_scratch/large/userexternal/hwang004/codex_mathcode_takeover_20261011/code_l3_original_filter_recovery_20261011/output_v1/units')
ISOLATED = Path('/leonardo_scratch/large/userexternal/hwang004/lana/l3_last_isolated_20261019')
BOUNDED = Path('/leonardo_scratch/large/userexternal/hwang004/lana/l3_last_bounded_20261020')
OUT = Path('/leonardo_work/EUHPC_E07_125/han/codex_recovery_20261014/takeover_20261019/fastclean/original_filter_union')


def atomic(path, value):
    pending = path.with_name(path.name + '.tmp')
    with pending.open('w') as stream:
        json.dump(value, stream, indent=2); stream.write('\n')
        stream.flush(); os.fsync(stream.fileno())
    pending.replace(path)


def input_units():
    units = []
    files = {}
    for lang in ['py', 'cpp']:
        paths = sorted((INPUT / lang).glob('*.parquet'))
        files[lang] = len(paths)
        for path in paths:
            with pq.ParquetFile(path) as parquet:
                for group in range(parquet.num_row_groups):
                    units.append(dict(id=lang + '__' + path.stem + '__rg' + str(group),
                        lang=lang, source=str(path), row_group=group,
                        source_rows=parquet.metadata.row_group(group).num_rows))
    if files != dict(py=147, cpp=167) or len(units) != 2826:
        raise RuntimeError('Original L3 source inventory does not match the full scope')
    return units


def closed_output(unit):
    lang, stem, group = unit['lang'], Path(unit['source']).stem, unit['row_group']
    basename = stem + '__rg' + str(group)
    candidates = []
    for provider, root in [('bounded_recovery', BOUNDED), ('isolated_recovery', ISOLATED), ('claude_original', CLAUDE)]:
        path = root / 'status' / lang / (basename + '.json')
        if not path.exists():
            continue
        meta = json.loads(path.read_text())
        if (meta['lang'], meta['src'], meta['row_group'], meta['rows']) != (lang, unit['source'], group, unit['source_rows']):
            raise RuntimeError('Completion metadata has a different source identity: ' + str(path))
        candidates.append(dict(provider=provider, receipt=str(path),
            passing=root / lang / (basename + '.parquet'),
            statuses=root / 'status' / lang / (basename + '.parquet'),
            rows=meta['rows'], kept=meta['kept'], status_counts=meta['status']))
    path = CODEX / unit['id'] / 'complete.json'
    if path.exists():
        meta = json.loads(path.read_text()); item = meta['item']
        if (item['lang'], item['source'], item['row_group'], meta['rows']) != (lang, unit['source'], group, unit['source_rows']):
            raise RuntimeError('Codex completion has a different source identity: ' + str(path))
        def output(name):
            resolved = (path.parent / meta['outputs'][name]['path']).resolve()
            if path.parent.resolve() not in resolved.parents:
                raise RuntimeError('Output escapes the completed unit')
            return resolved
        candidates.append(dict(provider='codex_original', receipt=str(path),
            passing=output('passing.parquet'), statuses=output('status.parquet'),
            rows=meta['rows'], kept=meta['kept'], status_counts=meta['status_counts']))
    if not candidates:
        return None
    selected = candidates[0]
    if sum(selected['status_counts'].values()) != unit['source_rows'] or selected['status_counts'].get('pass', 0) != selected['kept']:
        raise RuntimeError('Completion status totals do not cover the source rows')
    for key, expected in [('passing', selected['kept']), ('statuses', selected['rows'])]:
        with pq.ParquetFile(selected[key]) as parquet:
            if parquet.metadata.num_rows != expected:
                raise RuntimeError('Completed Parquet row count disagrees with receipt')
    return dict(unit, **{key: str(value) if isinstance(value, Path) else value
                        for key, value in selected.items()},
                shadowed_completed_providers=[entry['provider'] for entry in candidates[1:]])


def publish(wait=False):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / 'publish.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        units = input_units()
        closed = {}
        while True:
            for unit in units:
                if unit['id'] not in closed:
                    result = closed_output(unit)
                    if result:
                        closed[unit['id']] = result
            pending = [unit for unit in units if unit['id'] not in closed]
            counts = Counter()
            providers = Counter()
            for value in closed.values():
                counts.update(value['status_counts']); providers[value['provider']] += 1
            summary = dict(observed_utc=datetime.now(timezone.utc).isoformat(),
                expected_units=2826, completed_units=len(closed), missing_units=pending,
                original_rows=sum(unit['source_rows'] for unit in units),
                executed_rows=sum(value['rows'] for value in closed.values()),
                original_test_pass_rows=sum(value['kept'] for value in closed.values()),
                status_counts=dict(counts), selected_providers=dict(providers),
                complete=not pending, sft_admitted=False, global_question_source_dedup_complete=False,
                independent_test_repair_complete=False,
                interpretation='Original solution executed against provided tests, before cross-output deduplication and test repair; passing rows are not semantic correctness or SFT admissions.')
            atomic(OUT / 'status.json', summary)
            if not pending:
                listing = OUT / 'units.jsonl'
                temporary = listing.with_name(listing.name + '.tmp')
                with temporary.open('w') as stream:
                    for unit in units:
                        stream.write(json.dumps(closed[unit['id']], separators=(',', ':')) + '\n')
                    stream.flush(); os.fsync(stream.fileno())
                temporary.replace(listing)
                summary['unit_manifest'] = str(listing)
                atomic(OUT / 'manifest.json', summary)
                return summary
            if not wait:
                return summary
            time.sleep(30)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', action='store_true')
    args = parser.parse_args()
    print(json.dumps(publish(args.wait)), flush=True)

#!/usr/bin/env python3
"""Publish independently generated L3 answers after execution and native rendering.

Follows closed witness shards, keeps every pending decision, and commits global
question/original-source/answer-source keys with each accepted record. Original
solutions are supporting execution evidence only; they are not SFT targets.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import fcntl
import hashlib
import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import sys
import time
import pyarrow as pa
import pyarrow.parquet as pq
from binding import SourceIndex, sha_file
from witness import prepare, confirmed

ROOT=Path('/leonardo_scratch/large/userexternal/hwang004/lana/l3_testfix_witness_20261019')
SOURCE=Path('/leonardo_scratch/large/userexternal/hwang004/claude_sft_20261004/code_eval/testfix')
PREP=Path('/leonardo_scratch/large/userexternal/hwang004/codex_mathcode_takeover_20261011/code_preparation_v1/releases/prefix_v1')
OUT=Path('/leonardo_scratch/large/userexternal/hwang004/lana/l3_testfix_native_20261020_v2')
PREP_SHA='10947d26b3e9e176c41560089f974eebaaee3f564232825876305d694d365c1c'
MANIFEST_SHA='5aaab95100f257ef8d3ba9118967f9831722494c3021480362b2ebcbefc8cdf1'


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def atomic(path,value):
    temporary=path.with_name(path.name+'.tmp')
    with temporary.open('w') as stream:
        json.dump(value,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    temporary.replace(path)


def native_init():
    global NORMAL,TOK,RENDER,BENCH
    if sha_file(PREP/'prepare_prefix.py')!=PREP_SHA or sha_file(PREP/'prep_manifest.json')!=MANIFEST_SHA:
        raise ValueError('Pinned native preparation changed')
    spec=importlib.util.spec_from_file_location('pinned_l3_native',PREP/'prepare_prefix.py')
    prep=importlib.util.module_from_spec(spec);sys.modules[spec.name]=prep;spec.loader.exec_module(prep)
    manifest=json.loads((PREP/'prep_manifest.json').read_text())
    release=json.loads((PREP/'release_manifest.json').read_text())
    for name in ['original_sources/train_simplex_gpt_sft.py','original_sources/prepare_domain_data.py']:
        if sha_file(PREP/name)!=release['files'][name]:raise ValueError('Native rendering source changed')
    for name,pin in manifest['native']['tokenizer_files'].items():
        path=Path(manifest['native']['tokenizer_dir'])/name
        if path.stat().st_size!=pin['bytes'] or sha_file(path)!=pin['sha256']:raise ValueError('Native tokenizer changed')
    for pin in manifest['benchmarks'].values():
        if Path(pin['path']).stat().st_size!=pin['bytes'] or sha_file(pin['path'])!=pin['sha256']:
            raise ValueError('Benchmark exclusion inventory changed')
    BENCH=prep.BenchIndex(prep.load_benchmarks(manifest))
    NORMAL,TOK,RENDER=prep.load_native(PREP,Path(manifest['native']['tokenizer_dir']))


def render(row):
    try:
        messages=NORMAL(row['messages'])
        if [m['role'] for m in messages]!=['user','assistant']:raise ValueError('Native roles changed')
        answer=messages[1]['content']
        if answer.lstrip().startswith('<think>') and '</think>' not in answer:raise ValueError('Unclosed thinking section')
        # The fixed benchmark inventory is an exclusion check, not a quality veto.
        hits=BENCH.matches(dict(problem=row['problem'],answer=answer,solution=row['solution']))
        if hits:return dict(outcome='benchmark_overlap',matches=hits)
        full=TOK.render_chat_ids(messages,template='nemotron')
        prefix=TOK.render_chat_ids(messages[:1],add_generation_prompt=True,template='nemotron',enable_thinking=True)
        target=full[len(prefix):] if full[:len(prefix)]==prefix else TOK.render_assistant_target_ids(answer.lstrip(),template='nemotron')
        fits={}
        for length in [4096,8192,16384,32768]:
            turns=RENDER(messages,TOK,length,1024)
            fits[str(length)]=bool(turns) and all(turn[2] for turn in turns)
        if not any(fits.values()):return dict(outcome='native_length_pending',prefix_tokens=len(prefix),target_tokens=len(target))
        return dict(outcome='native_ready',native=dict(template='nemotron',prefix_tokens=len(prefix),target_tokens=len(target),
            serialized_tokens=len(full),fullfit=fits,max_block_size=1024,no_truncation=True,
            target_ids_sha256=digest(target),native_normalized_messages_sha256=digest(messages),
            recorded_messages_preserved=True,native_whitespace_normalization_applied=messages!=row['messages']))
    except (ValueError,TypeError,KeyError) as error:
        return dict(outcome='native_render_pending',reason=str(error))


def validate_proof(row,proof,index,kind='sft'):
    if proof.get('outcome')!='witnessed':raise ValueError('No successful execution witness')
    bound=index.bind(row,kind)
    if bound!=proof.get('source_binding'):raise ValueError('Original source binding changed')
    _,evidence=prepare(row['solution'],row['repaired_test'],row['lang'],nonce=proof['evidence']['nonce'])
    evidence['uninstrumented_repaired_test_sha256']=evidence.pop('original_test_sha256')
    if evidence!=proof['evidence'] or confirmed(proof['execution'],evidence)!=proof['confirmation'] or not proof['confirmation']['passed']:
        raise ValueError('Stored execution witness does not bind the actual answer/test')
    return bound


class Store:
    def __init__(self,path,binding):
        self.db=sqlite3.connect(path,timeout=120)
        self.db.executescript('''PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;
          CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT);
          CREATE TABLE IF NOT EXISTS keys(kind TEXT,k TEXT,seq INTEGER,PRIMARY KEY(kind,k));
          CREATE TABLE IF NOT EXISTS accepted(seq INTEGER PRIMARY KEY,payload TEXT,native_tokens INTEGER);
          CREATE TABLE IF NOT EXISTS decisions(candidate TEXT PRIMARY KEY,input_sha TEXT,outcome TEXT,detail TEXT);
          CREATE TABLE IF NOT EXISTS shards(id TEXT PRIMARY KEY,binding TEXT);
          CREATE TABLE IF NOT EXISTS parts(first_seq INTEGER PRIMARY KEY,last_seq INTEGER,manifest TEXT);''')
        identity=json.dumps(binding,sort_keys=True)
        old=self.db.execute("SELECT v FROM meta WHERE k='binding'").fetchone()
        if old and old[0]!=identity:raise ValueError('Publication source or native policy changed')
        self.db.execute("INSERT OR IGNORE INTO meta VALUES('binding',?)",(identity,));self.db.commit()

    def previous(self,key,input_sha):
        old=self.db.execute('SELECT input_sha,outcome FROM decisions WHERE candidate=?',(key,)).fetchone()
        if old and old[0]!=input_sha:raise ValueError('Previously inspected candidate changed')
        return old

    def decide(self,key,input_sha,outcome,detail,payload=None,keys=None):
        if self.previous(key,input_sha):return
        duplicates=[]
        if payload is not None:
            for kind,value in keys.items():
                old=self.db.execute('SELECT seq FROM keys WHERE kind=? AND k=?',(kind,value)).fetchone()
                if old:duplicates.append(dict(kind=kind,kept_seq=old[0]))
            if duplicates:outcome='duplicate';detail=dict(duplicates=duplicates)
            else:
                cursor=self.db.execute('INSERT INTO accepted(payload,native_tokens) VALUES(?,?)',(json.dumps(payload,separators=(',',':')),payload['native']['serialized_tokens']))
                for kind,value in keys.items():self.db.execute('INSERT INTO keys VALUES(?,?,?)',(kind,value,cursor.lastrowid))
        self.db.execute('INSERT INTO decisions VALUES(?,?,?,?)',(key,input_sha,outcome,json.dumps(detail,separators=(',',':'))))

    def flush(self,out,final=True):
        self.db.commit()
        last=self.db.execute('SELECT COALESCE(MAX(last_seq),0) FROM parts').fetchone()[0]
        while True:
            selected=list(self.db.execute('SELECT seq,payload FROM accepted WHERE seq>? ORDER BY seq LIMIT 4096',(last,)))
            if not selected or (not final and len(selected)<2048):return
            first,last=selected[0][0],selected[-1][0];values=[json.loads(body) for _,body in selected]
            name='part_%09d_%09d'%(first,last);files={}
            path=out/'parts'/(name+'.parquet');temporary=path.with_suffix('.parquet.tmp')
            table=pa.table(dict(uuid=[r['uuid'] for r in values],lang=[r['lang'] for r in values],
                messages=[r['messages'] for r in values],record_json=[json.dumps(r,separators=(',',':')) for r in values]))
            pq.write_table(table,temporary,compression='zstd',row_group_size=1024);temporary.replace(path)
            files['parquet']=dict(path=str(path),rows=len(values),sha256=sha_file(path),bytes=path.stat().st_size)
            for length in [16384,32768]:
                path=out/('sft_'+str(length))/(name+'.jsonl');temporary=path.with_suffix('.jsonl.tmp');kept=0
                with temporary.open('w') as stream:
                    for row in values:
                        if row['native']['fullfit'][str(length)]:stream.write(json.dumps(row,separators=(',',':'))+'\n');kept+=1
                    stream.flush();os.fsync(stream.fileno())
                temporary.replace(path);files[str(length)]=dict(path=str(path),rows=kept,sha256=sha_file(path),bytes=path.stat().st_size)
            self.db.execute('INSERT INTO parts VALUES(?,?,?)',(first,last,json.dumps(files)));self.db.commit()


def process(directory,store,index,pool,out):
    closed=json.loads((directory/'complete.json').read_text());family,shard=closed['family'],closed['shard'];name=family+'/'+shard
    source=SOURCE/family/('sft_'+shard+'.jsonl')
    def signature():
        stat=source.stat();return dict(bytes=stat.st_size,mtime_ns=stat.st_mtime_ns,inode=stat.st_ino)
    if signature()!=closed['binding']['input_signatures']['sft']:raise ValueError('Closed SFT source changed after execution')
    binding=dict(completion_sha256=sha_file(directory/'complete.json'),ledger_sha256=sha_file(directory/'results.jsonl'))
    old=store.db.execute('SELECT binding FROM shards WHERE id=?',(name,)).fetchone()
    if old:
        if json.loads(old[0])!=binding:raise ValueError('Published witness shard changed')
        return False
    proofs={};originals={};support={}
    with (directory/'results.jsonl').open() as stream:
        for line in stream:
            proof=json.loads(line)
            if proof['candidate_kind']=='sft':proofs[proof['input']['line']]=proof
            elif proof['candidate_kind']=='orig':originals[proof['input']['line']]=proof
    original_path=SOURCE/family/('orig_'+shard+'.jsonl')
    with original_path.open('rb') as stream:
        original_count=0
        for number,line in enumerate(stream,1):
            original_count+=1;proof=originals.get(number)
            if proof is None or proof['input']!=dict(path=str(original_path),line=number,sha256=hashlib.sha256(line).hexdigest()):
                raise ValueError('Original supporting candidate does not match its closed witness')
            if proof.get('outcome')!='witnessed':continue
            row=json.loads(line)
            try:bound=validate_proof(row,proof,index,'orig')
            except (ValueError,KeyError,TypeError):continue
            key=(bound['unit'],bound['original_uuid'],bound['question_sha256'],bound['source_body_sha256'],proof['evidence']['uninstrumented_repaired_test_sha256'])
            support[key]=proof
        if original_count!=len(originals):raise ValueError('Original supporting witness count changed')
    pending=[];seen=0
    def consume():
        for key,line_sha,row,proof,bound,value in pending:
            result=value.result()
            if result['outcome']!='native_ready':store.decide(key,line_sha,result['outcome'],result);continue
            row=dict(row);support_key=(bound['unit'],bound['original_uuid'],bound['question_sha256'],bound['source_body_sha256'],proof['evidence']['uninstrumented_repaired_test_sha256'])
            original=support.get(support_key)
            row['prior_pipeline_tier']=row.get('tier');row['prior_pipeline_verification']=row.pop('verification',None)
            row.update(tier='A' if original else 'B',native=result['native'],quality_level='repaired-test execution verified with distinct reached assertion sites',formal_correctness_proven=False)
            row['verification']=dict(new_answer_witness_confirmed=True,original_answer_witness_confirmed=bool(original),
                repaired_test_sha256=proof['evidence']['uninstrumented_repaired_test_sha256'],
                original_answer_witness_input=original['input'] if original else None)
            row['execution_witness']=proof;row['strict_dedup']=bound
            keys=dict(question=bound['question_sha256'],original_source=bound['source_body_sha256'],answer_source=hashlib.sha256(row['solution'].strip().encode()).hexdigest())
            store.decide(key,line_sha,'admitted',dict(witness=str(directory/'results.jsonl')),row,keys)
        pending.clear();store.flush(out,final=False)
    with source.open('rb') as stream:
        for number,line in enumerate(stream,1):
            seen+=1;key=name+':sft:'+str(number);line_sha=hashlib.sha256(line).hexdigest();proof=proofs.get(number)
            if proof is None or proof['input']!=dict(path=str(source),line=number,sha256=line_sha):raise ValueError('SFT candidate line does not match its closed witness')
            if store.previous(key,line_sha):continue
            if proof.get('outcome')!='witnessed':store.decide(key,line_sha,'execution_pending',dict(witness_outcome=proof.get('outcome')));continue
            row=json.loads(line)
            try:bound=validate_proof(row,proof,index)
            except (ValueError,KeyError,TypeError) as error:store.decide(key,line_sha,'proof_pending',dict(reason=str(error)));continue
            pending.append((key,line_sha,row,proof,bound,pool.submit(render,row)))
            if len(pending)>=512:consume()
    consume()
    store.flush(out)
    if seen!=len(proofs) or signature()!=closed['binding']['input_signatures']['sft']:raise ValueError('SFT ledger count or source changed')
    if sha_file(directory/'complete.json')!=binding['completion_sha256'] or sha_file(directory/'results.jsonl')!=binding['ledger_sha256']:raise ValueError('Witness changed during publication')
    store.db.execute('INSERT INTO shards VALUES(?,?)',(name,json.dumps(binding)));store.db.commit();print(json.dumps(dict(closed_shard=name,source_sft_rows=seen)),flush=True)
    return True


def manifest(store,out):
    parts=[json.loads(v) for v, in store.db.execute('SELECT manifest FROM parts ORDER BY first_seq')]
    counts=dict(store.db.execute('SELECT outcome,COUNT(*) FROM decisions GROUP BY outcome'))
    result=dict(observed_unix=time.time(),sft_rows=sum(v['parquet']['rows'] for v in parts),counts=counts,
        source_closed_shards=store.db.execute('SELECT COUNT(*) FROM shards').fetchone()[0],files=parts,
        native_tokens=store.db.execute('SELECT COALESCE(SUM(native_tokens),0) FROM accepted').fetchone()[0],
        strict_dedup='Any repeated exact UTF8.strip question, original source body, or tested answer source excludes the candidate; cross-language',
        original_solutions_used_as_sft_targets=False,model_calls=0,whole_l3_complete=False,
        fullfit_cohorts={str(n):sum(v[str(n)]['rows'] for v in parts) for n in [16384,32768]},
        quality='Execution evidence under independently repaired tests, not proof of general correctness',
        no_truncation=True,main_training_manifest_modified=False)
    atomic(out/'manifest.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='files'}),flush=True)


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=OUT);parser.add_argument('--workers',type=int,default=8);parser.add_argument('--seconds',type=int,default=20700)
    args=parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID') or not 1<=args.workers<=8:parser.error('Existing CPU allocation required,1..8workers')
    for name in ['parts','sft_16384','sft_32768']:(args.out/name).mkdir(parents=True,exist_ok=True)
    with (args.out/'publish.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);index=SourceIndex()
        binding=dict(worker_sha256=sha_file(__file__),original_index=index.content_sha256,prep_sha256=PREP_SHA,native_manifest_sha256=MANIFEST_SHA,
            witness_source_sha256=sha_file(Path(__file__).with_name('witness.py')),binding_source_sha256=sha_file(Path(__file__).with_name('binding.py')))
        store=Store(args.out/'state.sqlite',binding);store.flush(args.out);deadline=time.monotonic()+args.seconds
        with ProcessPoolExecutor(args.workers,mp_context=multiprocessing.get_context('spawn'),initializer=native_init) as pool:
            while time.monotonic()<deadline:
                progress=False
                for path in sorted(ROOT.glob('prod_*/*/complete.json')):
                    progress=process(path.parent,store,index,pool,args.out) or progress
                    if time.monotonic()>=deadline:break
                manifest(store,args.out)
                if not progress:time.sleep(30)


if __name__=='__main__':main()

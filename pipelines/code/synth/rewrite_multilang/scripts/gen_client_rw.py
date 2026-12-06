#!/usr/bin/env python3
"""Rewrite pilot copy of codesyn gen_client.py (sha 45e7de5b); only change (Claude 623cf627 rewrite agent, 2026-11-28): every
output row also carries t0/t1 (request start/end epoch seconds) so per-mode fleet throughput can be measured.
Teacher client for code synthesis (Claude 623cf627, 2026-11-23).

Reads request rows (jsonl: id, kind, messages, meta) and sends them to the Flash-Next fleet (instances registered as
FLEET_DIR/instances/*.json with base_url; served model name "teacher"). Thinking on (chat_template_kwargs.enable_thinking);
the vLLM servers return the reasoning in message["reasoning"]. Output rows: id, kind, meta, content, reasoning_chars,
finish_reason, usage, instance, seconds, status. Resumable: ids already present in OUT (status ok) are skipped. Stops
dispatching at --end-epoch. Usage:
  gen_client.py --requests REQ.jsonl --out OUT.jsonl --fleet-dir DIR [--per-instance 192] [--max-tokens 16384]
                [--temperature 0.7] [--end-epoch EPOCH] [--no-think]"""
import argparse, asyncio, glob, json, os, random, time

import aiohttp


def load_instances(fleet_dir):
    out = []
    for p in sorted(glob.glob(os.path.join(fleet_dir, "instances", "*.json"))):
        try:
            d = json.load(open(p))
            if d.get("base_url"):
                b = d["base_url"].rstrip("/")
                out.append(b[:-3] if b.endswith("/v1") else b)  # fleet registrations end in /v1 (pilot 65194202 failed on /v1/v1)
        except Exception:
            pass
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--fleet-dir", required=True); ap.add_argument("--per-instance", type=int, default=192)
    ap.add_argument("--max-tokens", type=int, default=16384); ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--top-p", type=float, default=0.95); ap.add_argument("--end-epoch", type=float, default=0)
    ap.add_argument("--no-think", action="store_true"); ap.add_argument("--timeout", type=float, default=2400)
    a = ap.parse_args()
    done = set()
    if os.path.exists(a.out):
        for l in open(a.out):
            try:
                r = json.loads(l)
                if r.get("status") == "ok":
                    done.add(r["id"])
            except ValueError:
                pass
    todo = [json.loads(l) for l in open(a.requests)]
    todo = [r for r in todo if r["id"] not in done]
    random.Random(0).shuffle(todo)
    print(json.dumps(dict(event="start", todo=len(todo), done=len(done))), flush=True)
    queue = asyncio.Queue()
    for r in todo:
        queue.put_nowait(r)
    out = open(a.out, "a")
    stats = dict(ok=0, err=0, length=0)
    sem = {}
    timeout = aiohttp.ClientTimeout(total=a.timeout, connect=30)

    async def one(session, base, req):
        body = dict(model="teacher", messages=req["messages"], max_tokens=a.max_tokens, temperature=a.temperature,
                    top_p=a.top_p, chat_template_kwargs=dict(enable_thinking=not a.no_think))
        t0 = time.time()
        try:
            async with session.post(base + "/v1/chat/completions", json=body) as resp:
                js = await resp.json(content_type=None)
                status = resp.status
        except Exception as e:
            return dict(id=req["id"], kind=req.get("kind"), meta=req.get("meta"), status="error", error=repr(e)[:300],
                        instance=base, seconds=time.time() - t0, t0=round(t0, 2), t1=round(time.time(), 2))
        if status != 200 or not js.get("choices"):
            return dict(id=req["id"], kind=req.get("kind"), meta=req.get("meta"), status="error",
                        error=("http %s " % status) + json.dumps(js)[:300], instance=base, seconds=time.time() - t0,
                        t0=round(t0, 2), t1=round(time.time(), 2))
        c = js["choices"][0]; m = c.get("message") or {}
        think = m.get("reasoning") or m.get("reasoning_content") or ""
        return dict(id=req["id"], kind=req.get("kind"), meta=req.get("meta"), status="ok", content=m.get("content") or "",
                    reasoning_chars=len(think), finish_reason=c.get("finish_reason"), usage=js.get("usage"),
                    instance=base, seconds=round(time.time() - t0, 1), t0=round(t0, 2), t1=round(time.time(), 2))

    async def worker(session, base):
        while True:
            if a.end_epoch and time.time() > a.end_epoch:
                return
            try:
                req = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            res = await one(session, base, req)
            if res["status"] == "ok":
                stats["ok"] += 1
                stats["length"] += res.get("finish_reason") == "length"
            else:
                stats["err"] += 1
                if req.get("_tries", 0) < 3:
                    req["_tries"] = req.get("_tries", 0) + 1
                    queue.put_nowait(req)
                    await asyncio.sleep(5)
                    continue
            out.write(json.dumps(res) + "\n"); out.flush()

    async with aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(limit=0)) as session:
        tasks, started = [], set()
        last = 0
        while not queue.empty() and not (a.end_epoch and time.time() > a.end_epoch):
            for base in load_instances(a.fleet_dir):
                if base not in started:
                    started.add(base)
                    tasks += [asyncio.create_task(worker(session, base)) for _ in range(a.per_instance)]
                    print(json.dumps(dict(event="instance", base=base, n=len(started))), flush=True)
            if time.time() - last > 300:
                print(json.dumps(dict(event="progress", t=int(time.time()), queue=queue.qsize(), **stats)), flush=True)
                last = time.time()
            await asyncio.sleep(30)
        await asyncio.gather(*tasks)
    print(json.dumps(dict(event="end", queue=queue.qsize(), **stats)), flush=True)


if __name__ == "__main__":
    asyncio.run(main())

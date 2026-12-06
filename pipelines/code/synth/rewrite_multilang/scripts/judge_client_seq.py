#!/usr/bin/env python3
"""DSV41 judge client, sequential votes (Claude 623cf627, 2026-12-06): copy of judge_client.py; the request file holds vote 0
only, and a vote-1 request (same messages) is queued as soon as vote 0 parses PASS. Resume also queues the missing vote 1 of
finished vote-0 PASS rows. Result = both votes PASS, identical to judging every row twice.
Original header: DSV41 judge client (Claude 623cf627, 2026-12-06). stdlib only.
usage: judge_client.py URL REQUESTS OUT CONCURRENCY END_EPOCH
  POST URL/v1/chat/completions, model dsv41, official sampling (temperature 1.0, top_p 1.0, max_tokens 262144; Han 12-02),
  default chat template = thinking mode, reasoning effort high. Resumable: ids already in OUT are skipped. One JSON line per
  finished request: id rid vote src lang content reasoning_chars finish_reason usage seconds. Failed requests (3 tries) go to
  OUT.errors. Stops dispatching at END_EPOCH; waits for in-flight requests up to END_EPOCH + 300 s. Logs a progress line
  every 60 s to stdout (done, completion tokens/s over the last minute)."""
import json, os, queue, re, sys, threading, time, urllib.request, urllib.error
VRE = re.compile(r"VERDICT:\s*(PASS|FAIL)", re.I)


def is_pass(text):
    m = None
    for m in VRE.finditer(text or ""):
        pass
    return bool(m) and m.group(1).upper() == "PASS"

URL, REQ, OUT, CONC, END = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5])
MAXTOK = int(os.environ.get("JUDGE_MAXTOK", "262144"))
done = set()
v0pass = set()
if os.path.exists(OUT):
    with open(OUT) as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            done.add(d["id"])
            if d.get("vote") == 0 and is_pass(d.get("content")):
                v0pass.add(d["rid"])
todo = []
with open(REQ) as f:
    for line in f:
        r = json.loads(line)
        if r["id"] not in done:
            todo.append(r)
        elif r["rid"] in v0pass and r["rid"] + "#v1" not in done:
            todo.append(dict(r, id=r["rid"] + "#v1", vote=1))
print("%s todo %d (done %d) conc %d end %d" % (time.strftime("%FT%TZ", time.gmtime()), len(todo), len(done), CONC, END), flush=True)
q = queue.Queue()
for r in todo:
    q.put(r)
lock = threading.Lock()
fo = open(OUT, "a")
fe = open(OUT + ".errors", "a")
stats = dict(n=0, ctok=0, ptok=0, err=0)
hist = []


def call(r, maxtok):
    body = {"model": "dsv41", "messages": r["messages"], "temperature": 1.0, "top_p": 1.0, "max_tokens": maxtok}
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=10800) as resp:
        d = json.loads(resp.read())
    ch = d["choices"][0]
    m = ch.get("message") or {}
    rs = m.get("reasoning_content") or m.get("reasoning") or ""
    return dict(id=r["id"], rid=r["rid"], vote=r["vote"], src=r.get("src"), lang=r.get("lang"), content=m.get("content") or "",
                reasoning_chars=len(rs), reasoning_tail=rs[-1500:], finish_reason=ch.get("finish_reason"), usage=d.get("usage"),
                seconds=round(time.time() - t0, 1), maxtok=maxtok)


INFLIGHT = [0]


def worker():
    while time.time() < END:
        try:
            r = q.get(timeout=5)
        except queue.Empty:
            with lock:
                busy = INFLIGHT[0]
            if busy == 0:
                return   # nothing queued and nothing in flight that could still queue a vote 1
            continue
        with lock:
            INFLIGHT[0] += 1
        try:
            handle(r)
        finally:
            with lock:
                INFLIGHT[0] -= 1


def handle(r):
    if True:
        maxtok, err = MAXTOK, None
        for attempt in range(3):
            try:
                rec = call(r, maxtok)
                with lock:
                    fo.write(json.dumps(rec) + "\n"); fo.flush()
                    u = rec.get("usage") or {}
                    stats["n"] += 1; stats["ctok"] += u.get("completion_tokens", 0); stats["ptok"] += u.get("prompt_tokens", 0)
                if r.get("vote") == 0 and is_pass(rec.get("content")):
                    q.put(dict(r, id=r["rid"] + "#v1", vote=1))
                err = None
                break
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")[:500]
                err = "HTTP %d %s" % (e.code, msg)
                if e.code == 400 and "context length" in msg.lower():
                    maxtok = max(1024, maxtok - 16384)
                time.sleep(5)
            except Exception as e:  # noqa: BLE001
                err = repr(e)[:500]
                time.sleep(10)
        if err:
            with lock:
                fe.write(json.dumps(dict(id=r["id"], error=err)) + "\n"); fe.flush(); stats["err"] += 1


ts = [threading.Thread(target=worker, daemon=True) for _ in range(CONC)]
for t in ts:
    t.start()
last = (time.time(), 0)
while any(t.is_alive() for t in ts):
    time.sleep(5)
    now = time.time()
    if now - last[0] >= 60:
        with lock:
            n, c = stats["n"], stats["ctok"]
        print("%s done %d err %d ctok %d (%.0f tok/s last min) ptok %d" % (time.strftime("%FT%TZ", time.gmtime()), n, stats["err"], c,
              (c - last[1]) / (now - last[0]), stats["ptok"]), flush=True)
        last = (now, c)
    if now > END + 300:
        print("end+300 reached; exiting with requests in flight", flush=True)
        break
print("%s FINISHED done %d err %d ctok %d ptok %d left %d" % (time.strftime("%FT%TZ", time.gmtime()), stats["n"], stats["err"],
      stats["ctok"], stats["ptok"], q.qsize()), flush=True)

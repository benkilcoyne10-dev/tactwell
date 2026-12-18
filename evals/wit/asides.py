"""The aside made apart (wit.REMARK_SYSTEM) for every fact the picker offers on the welcome moments of both sets,
in one sitting, so a phrase used once is refused after (as WitLog.said does). Prints each aside, kept or dropped."""
import json,sys,time,urllib.request
sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8")
from basil.brain import wit
from basil.brain.local_engine import CTX_FLOOR
facts=[]
for name in ("moments2.jsonl","moments.jsonl"):
    for l in open(__import__("pathlib").Path(__file__).with_name(name),encoding="utf-8"):
        r=json.loads(l)
        if r["welcome"] and r.get("facts"):
            c=wit.choose(r["said"],r.get("data",""),[wit.Fact(f["kind"],f["text"],day=f.get("day","")) for f in r["facts"]],"full")
            if c.allowed: facts.append((r["id"],c.fact))
kept=0; ts=[]; said=[]
for i,f in facts:
    body={"model":"tactwell-fast","stream":False,"keep_alive":"10m","messages":[{"role":"system","content":wit.REMARK_SYSTEM},{"role":"user","content":wit.remark_prompt(f)}],"options":{"num_ctx":CTX_FLOOR,"num_predict":wit.REMARK_MAX_TOKENS,"temperature":0.7}}
    t=time.perf_counter()
    raw=json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/chat",json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=120).read())["message"]["content"]
    ts.append(time.perf_counter()-t)
    k=wit.check_remark(raw,f,before=said); kept+=bool(k)
    if k: said.append(k)
    print(i,"|",f.text,"|",raw.strip().replace("\n"," ")[:90],"|","KEPT" if k else "drop")
ts.sort(); print(f"kept {kept} of {len(facts)}; p50 {ts[len(ts)//2]:.2f}s max {ts[-1]:.2f}s")

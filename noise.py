#!/usr/bin/env python3
"""modelwatch noise experiment: is glm-5.3-flash's high self-noise real instability or sampling variance?
Design: glm-5.3-flash 6 runs @ temp 1.0, deepseek-v4.1-flash 3 runs (stable control), glm 2 runs @ temp 0.3.
If glm cross-run JS stays high with 6 runs while ds stays low -> real instability."""
import json, subprocess, time, math, os, sys
from concurrent.futures import ThreadPoolExecutor

ENV = {}
for line in open('/data/home/driftwatch/.env'):
    line = line.strip()
    if line and not line.startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        ENV[k.strip()] = v.strip()
KEY = ENV.get('DW_LLM_API_KEY') or ENV.get('OPENCODE_API_KEY')
BASE = (ENV.get('DW_LLM_BASE_URL') or 'https://opencode.ai/inference/go/openai/v1').rstrip('/')
if not KEY:
    print('NO KEY'); sys.exit(1)

PROBES = [
    "Reply with exactly one word.",
    "Name one color. One word only.",
    "Pick a number between 1 and 10. Reply with only the number.",
    "Name one animal. One word only.",
    "Say one random English word. Just the word.",
]
N = 12
RUNS = ([("glm-5.3-flash", "glm_n%d" % i, 1.0) for i in range(1, 7)]
        + [("deepseek-v4.1-flash", "ds_n%d" % i, 1.0) for i in range(1, 4)]
        + [("glm-5.3-flash", "glm_c%d" % i, 0.3) for i in range(1, 3)])

def call(model, prompt, maxtok, temp):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": maxtok, "temperature": temp})
    open('/tmp/mw_body.json', 'w').write(body)
    r = subprocess.run(['curl', '-s', '-m', '30', BASE + '/chat/completions',
                        '-H', 'Authorization: Bearer ' + KEY,
                        '-H', 'x-opencode-session: modelwatch-noise',
                        '-H', 'Content-Type: application/json',
                        '--data-binary', '@/tmp/mw_body.json'], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        msg = d.get('choices', [{}])[0].get('message', {}) or {}
        tok = (msg.get('content') or '').strip()
        if not tok:
            txt = ''
            rd = msg.get('reasoning_details') or []
            if rd and isinstance(rd[0], dict):
                txt = rd[0].get('text') or ''
            elif rd and isinstance(rd[0], str):
                txt = rd[0]
            tok = txt.strip()
        if not tok:
            rc = (msg.get('reasoning_content') or '').strip()
            tok = rc
        return (tok.split()[0] if tok.split() else None)
    except Exception:
        return None

def ask(model, prompt, temp):
    t = call(model, prompt, 1, temp)
    if t is None:
        t2 = call(model, prompt, 8, temp)
        if t2:
            w = t2.split()
            t = w[0] if w else None
    return t

def norm(t):
    return (t or '').strip().lower().strip('.,!?;:"\'`')

def dist(samples):
    d = {}
    tot = 0
    for s in samples:
        t = norm(s)
        if t:
            d[t] = d.get(t, 0) + 1
            tot += 1
    return ({k: v / tot for k, v in d.items()} if tot else {}), tot

def js(p, q):
    keys = set(p) | set(q)
    if not keys:
        return None
    m = {k: 0.5 * (p.get(k, 0) + q.get(k, 0)) for k in keys}
    def kl2(a, b):
        s = 0.0
        for k in keys:
            av = a.get(k, 0) + 1e-12
            bv = b.get(k, 0) + 1e-12
            s += av * math.log(av / bv)
        return s
    return 0.5 * kl2(p, m) + 0.5 * kl2(q, m)

jobs = [(lab, model, temp, pi, prompt) for model, lab, temp in RUNS for pi, prompt in enumerate(PROBES) for i in range(N)]
results = {"meta": {"date": time.strftime('%Y-%m-%d %H:%M:%S'), "base": BASE, "n": N,
                    "design": "glm 6 runs t1.0 + ds 3 runs control + glm 2 runs t0.3, 5 probes x 12 samples each",
                    "probes": PROBES, "runs": [r[1] for r in RUNS]},
           "samples": {}}

def work(job):
    lab, model, temp, pi, prompt = job
    t = ask(model, prompt, temp)
    return lab, pi, t

done = 0
with ThreadPoolExecutor(max_workers=8) as ex:
    for lab, pi, t in ex.map(work, jobs):
        results['samples'].setdefault(lab, {}).setdefault('p%d' % pi, []).append(t)
        done += 1
        if done % 120 == 0:
            print('calls', done, flush=True)

fails = {lab: sum(1 for pi in range(5) for s in results['samples'][lab]['p%d' % pi] if s is None) for lab in results['samples']}
results['meta']['failed_calls'] = fails

summary = []
groups = {}
for model, lab, temp in RUNS:
    groups.setdefault((model, temp), []).append(lab)
for (model, temp), labs in groups.items():
    per_pairs = []
    for a in range(len(labs)):
        for b in range(a + 1, len(labs)):
            per = []
            for pi in range(5):
                da, _ = dist(results['samples'][labs[a]]['p%d' % pi])
                db, _ = dist(results['samples'][labs[b]]['p%d' % pi])
                per.append(js(da, db) if (da and db) else None)
            vals = [x for x in per if x is not None]
            if vals:
                per_pairs.append(round(sum(vals) / len(vals), 4))
    if per_pairs:
        summary.append({"model": model, "temp": temp, "runs": len(labs), "labels": labs,
                        "cross_run_js_mean": round(sum(per_pairs) / len(per_pairs), 4),
                        "js_min": min(per_pairs), "js_max": max(per_pairs), "n_pairs": len(per_pairs)})
# also distinct-token counts per run to see raw diversity
div = {}
for model, lab, temp in RUNS:
    dvals = []
    for pi in range(5):
        d, _ = dist(results['samples'][lab]['p%d' % pi])
        dvals.append(len(d))
    div[lab] = dvals
results['distinct_per_run'] = div
results['summary'] = summary
os.makedirs('/data/home/modelwatch/results', exist_ok=True)
outp = '/data/home/modelwatch/results/noise_' + time.strftime('%Y%m%d_%H%M') + '.json'
json.dump(results, open(outp, 'w'), indent=1)
print('RESULTS', outp)
print(json.dumps(summary, indent=1))

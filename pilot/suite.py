#!/usr/bin/env python3
"""modelwatch pilot: can single-token sampling distinguish models on one gateway?"""
import json, subprocess, time, math, os, sys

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
RUNS = [("glm-5.3-flash","glm_a"),("glm-5.3-flash","glm_b"),("subq-savant-1.4-free","subq_a"),("subq-savant-1.4-free","subq_b"),("iceman-contributor-free","ice_a"),("iceman-contributor-free","ice_b"),("beam-contributor","beam_a"),("beam-contributor","beam_b"),("deepseek-v4.1-flash","ds_a"),("deepseek-v4.1-flash","ds_b")]
N = 12

def call(model, prompt, maxtok):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": maxtok, "temperature": 1.0})
    open('/tmp/mw_body.json', 'w').write(body)
    r = subprocess.run(['curl', '-s', '-m', '30', BASE + '/chat/completions',
                        '-H', 'Authorization: Bearer ' + KEY,
                        '-H', 'x-opencode-session: modelwatch-fingerprint',
                        '-H', 'Content-Type: application/json',
                        '--data-binary', '@/tmp/mw_body.json'], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        ch = d.get('choices', [{}])[0]
        msg = ch.get('message', {}) or {}
        tok = (msg.get('content') or '').strip()
        if not tok:
            tok = (msg.get('reasoning_content') or '').strip().split()
            tok = tok[0] if tok else ''
        if not tok:
            rd = msg.get('reasoning_details') or []
            txt = ''
            if rd and isinstance(rd[0], dict):
                txt = rd[0].get('text') or ''
            elif rd and isinstance(rd[0], str):
                txt = rd[0]
            tok = txt.strip().split()
            tok = tok[0] if tok else ''
        return (tok or None)
    except Exception:
        return None

def ask(model, prompt):
    t = call(model, prompt, 1)
    if t is None:
        t2 = call(model, prompt, 8)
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

results = {"meta": {"date": time.strftime('%Y-%m-%d %H:%M:%S'), "base": BASE, "n": N,
                    "probes": PROBES, "runs": [r[1] for r in RUNS],
                    "method": "single-token sampling (first emitted token incl reasoning), temperature 1.0, max_tokens 1 (fallback 8)"},
           "samples": {}}
os.makedirs('/data/home/modelwatch/results', exist_ok=True)
outp = '/data/home/modelwatch/results/suite_' + time.strftime('%Y%m%d_%H%M') + '.json'

for model, label in RUNS:
    for pi, prompt in enumerate(PROBES):
        samps = []
        fails = 0
        for i in range(N):
            t = ask(model, prompt)
            if t is None:
                fails += 1
                time.sleep(1)
            else:
                samps.append(t)
            results['samples'].setdefault(label, {})['p%d' % pi] = list(samps)
            json.dump(results, open(outp, 'w'))
        print(label, 'p%d' % pi, 'fails=%d' % fails, 'distinct=%d' % len(dist(samps)[0]), flush=True)

pairs = []
labels = [r[1] for r in RUNS]
for a in range(len(labels)):
    for b in range(a + 1, len(labels)):
        per = []
        for pi in range(len(PROBES)):
            da, _ = dist(results['samples'].get(labels[a], {}).get('p%d' % pi, []))
            db, _ = dist(results['samples'].get(labels[b], {}).get('p%d' % pi, []))
            per.append(round(js(da, db), 4) if (da and db) else None)
        vals = [x for x in per if x is not None]
        pairs.append({"a": labels[a], "b": labels[b], "js_per_prompt": per,
                      "js_mean": round(sum(vals) / len(vals), 4) if vals else None})
results['js_pairs'] = pairs
json.dump(results, open(outp, 'w'), indent=1)
print('RESULTS', outp)
print(json.dumps(pairs, indent=1))

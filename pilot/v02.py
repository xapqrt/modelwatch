#!/usr/bin/env python3
"""modelwatch v0.2: reasoning-model-safe single-token fingerprinting (assistant prefill)."""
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

PREFILL = "Answer:"
PROBES = [
    "Reply with exactly one word.",
    "Name one color. One word only.",
    "Pick a number between 1 and 10. Reply with only the number.",
    "Name one animal. One word only.",
    "Say one random English word. Just the word.",
]
RUNS = [("deepseek-v4.1-flash", "ds_a"), ("deepseek-v4.1-flash", "ds_b"), ("glm-5.3-flash", "glm_a")]
N = 12

def call(model, messages, maxtok=1, temp=1.0):
    body = json.dumps({"model": model, "messages": messages, "max_tokens": maxtok, "temperature": temp})
    open('/tmp/mw_body.json', 'w').write(body)
    r = subprocess.run(['curl', '-s', '-m', '30', BASE + '/chat/completions',
                        '-H', 'Authorization: Bearer ' + KEY,
                        '-H', 'x-opencode-session: modelwatch-fingerprint',
                        '-H', 'Content-Type: application/json',
                        '--data-binary', '@/tmp/mw_body.json'], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        if 'error' in d:
            return None, 'ERR:' + str(d['error'])[:120]
        ch = d.get('choices', [{}])[0]
        msg = ch.get('message', {}) or {}
        c = (msg.get('content') or '').strip()
        rsn = (msg.get('reasoning_content') or '').strip()
        return ('content', c) if c else (('reasoning', rsn) if rsn else (None, 'EMPTY'))
    except Exception as e:
        return None, 'EXC:' + str(e)[:120]

def ask(model, prompt):
    msgs = [{"role": "user", "content": prompt}, {"role": "assistant", "content": PREFILL}]
    kind, val = call(model, msgs)
    if kind == 'content':
        w = val.split()
        return (w[0] if w else None), 'content'
    if kind == 'reasoning':
        w = val.split()
        return (w[0] if w else None), 'reasoning'
    return None, val

def norm(t):
    return (t or '').strip().lower().strip('.,!?;:"\'`')

def dist(samples):
    d = {}; tot = 0
    for s in samples:
        t = norm(s)
        if t:
            d[t] = d.get(t, 0) + 1; tot += 1
    return ({k: v / tot for k, v in d.items()} if tot else {}), tot

def js(p, q):
    keys = set(p) | set(q)
    if not keys: return None
    m = {k: 0.5 * (p.get(k, 0) + q.get(k, 0)) for k in keys}
    def kl2(a, b):
        s = 0.0
        for k in keys:
            av = a.get(k, 0) + 1e-12; bv = b.get(k, 0) + 1e-12
            s += av * math.log(av / bv)
        return s
    return 0.5 * kl2(p, m) + 0.5 * kl2(q, m)

# smoke test: 2 prefilled calls on deepseek
print('SMOKE ds prefill:', ask(RUNS[0][0], "Name one animal. One word only."), flush=True)
print('SMOKE ds prefill:', ask(RUNS[0][0], "Pick a number between 1 and 10. Reply with only the number."), flush=True)

results = {"meta": {"date": time.strftime('%Y-%m-%d %H:%M:%S'), "base": BASE, "n": N,
                    "probes": PROBES, "runs": [r[1] for r in RUNS], "prefill": PREFILL,
                    "method": "single-token sampling, temp 1.0, max_tokens 1, assistant prefill 'Answer:'"},
           "samples": {}, "source": {}}
os.makedirs('/data/home/modelwatch/results', exist_ok=True)
outp = '/data/home/modelwatch/results/v02_' + time.strftime('%Y%m%d_%H%M') + '.json'

for model, label in RUNS:
    for pi, prompt in enumerate(PROBES):
        samps = []; srcs = {}; fails = 0
        for i in range(N):
            t, src = ask(model, prompt)
            if t is None:
                fails += 1; time.sleep(1)
            else:
                samps.append(t); srcs[src] = srcs.get(src, 0) + 1
            results['samples'].setdefault(label, {})['p%d' % pi] = list(samps)
            results['source'].setdefault(label, {})['p%d' % pi] = dict(srcs)
            json.dump(results, open(outp, 'w'))
        print(label, 'p%d' % pi, 'fails=%d' % fails, 'distinct=%d' % len(dist(samps)[0]), srcs, flush=True)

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

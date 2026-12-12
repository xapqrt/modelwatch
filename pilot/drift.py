#!/usr/bin/env python3
"""modelwatch drift mode: re-fingerprint one endpoint and compare to the DB baseline.

Same sampling method as suite.py (first emitted token incl reasoning, temp 1.0,
max_tokens 1 with fallback 8) so fresh runs are comparable with the stored DB.

Alert rule: per-probe JS vs the DB's merged distribution, mean over probes.
Drift if mean_js > threshold, where threshold defaults to
max(0.10, 1.5 x model's stored self_js_mean). Also flags sharp changes:
a DB token with >=25% mass that vanished, or a fresh token with >=25% mass
the DB never saw (freq 0 or <2%).

Usage: drift.py <db_key> [--samples N] [--runs R] [--threshold X] [--db PATH]
Exit code 0 = no drift, 1 = drift detected (cron-friendly).
"""
import json, math, subprocess, sys, time, os, argparse

parser = argparse.ArgumentParser()
parser.add_argument('model_key', help='key inside the DB, e.g. ds, glm, beam')
parser.add_argument('--samples', type=int, default=12)
parser.add_argument('--runs', type=int, default=1)
parser.add_argument('--threshold', type=float, default=None)
parser.add_argument('--db', default=os.path.join(os.path.dirname(__file__), '..', 'results', 'fingerprint_db.json'))
args = parser.parse_args()

ENV = {}
for line in open('/data/home/driftwatch/.env'):
    line = line.strip()
    if line and not line.startswith('#') and '=' in line:
        k, v = line.split('=', 1)
        ENV[k.strip()] = v.strip()
KEY = ENV.get('DW_LLM_API_KEY') or ENV.get('OPENCODE_API_KEY')
BASE = (ENV.get('DW_LLM_BASE_URL') or 'https://opencode.ai/inference/go/openai/v1').rstrip('/')
if not KEY:
    print('NO KEY'); sys.exit(2)

try:
    DB = json.load(open(args.db))
    PROBES = DB['meta']['probes']
    if args.model_key not in DB['models']:
        print('MODEL NOT IN DB:', args.model_key, 'have:', list(DB['models'])); sys.exit(2)
    entry = DB['models'][args.model_key]
    # The DB stores runs as labels (ds_a, glm_b...), not model ids; keep the
    # label -> real model id map in one place (matches suite.py's RUNS list).
    MODEL_IDS = {
        'glm': 'glm-5.3-flash',
        'subq': 'subq-savant-1.4-free',
        'ice': 'iceman-contributor-free',
        'beam': 'beam-contributor',
        'ds': 'deepseek-v4.1-flash',
    }
    real_id = DB['meta'].get('model_ids', {}).get(args.model_key) or MODEL_IDS.get(args.model_key)
    if not real_id:
        print('NO MODEL ID MAPPED for', args.model_key, '- pass --model-id'); sys.exit(2)

    def call(model, prompt, maxtok):
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                           "max_tokens": maxtok, "temperature": 1.0})
        open('/tmp/mw_body.json', 'w').write(body)
        r = subprocess.run(['curl', '-s', '-m', '30', BASE + '/chat/completions',
                            '-H', 'Authorization: Bearer ' + KEY,
                            '-H', 'x-opencode-session: modelwatch-drift',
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

    per_probe = []
    sharp = []
    for pi, prompt in enumerate(PROBES):
        samps = []
        fails = 0
        for r in range(args.runs):
            for i in range(args.samples):
                t = ask(real_id, prompt)
                if t is None:
                    fails += 1
                    time.sleep(1)
                else:
                    samps.append(t)
        fresh, tot = dist(samps)
        base = entry['vocab_per_probe'].get('p%d' % pi, {})
        d = js(fresh, base) if (fresh and base) else None
        per_probe.append({'probe': 'p%d' % pi, 'js': round(d, 4) if d is not None else None,
                          'n': tot, 'fails': fails, 'top_fresh': sorted(fresh.items(), key=lambda x: -x[1])[:3]})
        # sharp-change check
        top_base = {k: v for k, v in base.items() if v >= 0.25}
        top_fresh = {k: v for k, v in fresh.items() if v >= 0.25}
        for k, v in top_base.items():
            if fresh.get(k, 0) < 0.02:
                sharp.append('p%d: DB mass %.0f%% on "%s" dropped to <2%%' % (pi, v * 100, k))
        for k, v in top_fresh.items():
            if base.get(k, 0) < 0.02:
                sharp.append('p%d: fresh mass %.0f%% on "%s" (DB had <2%%)' % (pi, v * 100, k))

    vals = [x['js'] for x in per_probe if x['js'] is not None]
    mean_js = round(sum(vals) / len(vals), 4) if vals else None
    total_ok = sum(pp['n'] for pp in per_probe)
    total_expected = len(PROBES) * args.runs * args.samples
    if total_ok < 0.5 * total_expected:
        print('model=%s ERROR insufficient samples: %d/%d answered' % (real_id, total_ok, total_expected))
        sys.exit(2)
    self_js = entry.get('self_js_mean')
    thr = args.threshold if args.threshold is not None else max(0.10, 1.5 * (self_js or 0.10))
    drift = (mean_js is not None and mean_js > thr) or bool(sharp)

    out = {'meta': {'date': time.strftime('%Y-%m-%d %H:%M:%S'), 'db_date': DB['meta'].get('date'),
                    'model_key': args.model_key, 'model_id': real_id, 'base': BASE,
                    'samples': args.samples, 'runs': args.runs,
                    'method': 'same as DB: first emitted token incl reasoning, temp 1.0, max_tokens 1 (fallback 8)'},
           'per_probe': per_probe, 'mean_js': mean_js, 'self_js_mean_in_db': self_js,
           'threshold': round(thr, 4), 'sharp_changes': sharp, 'drift': drift}
    os.makedirs('/data/home/modelwatch/results', exist_ok=True)
    outp = '/data/home/modelwatch/results/drift_%s_%s.json' % (args.model_key, time.strftime('%Y%m%d_%H%M'))
    json.dump(out, open(outp, 'w'), indent=1)
    print('RESULT_FILE', outp)
    print('model=%s mean_js=%s self_js_db=%s threshold=%s drift=%s' % (real_id, mean_js, self_js, round(thr, 4), drift))
    for s in sharp:
        print('SHARP:', s)
    for p in per_probe:
        print(' ', p['probe'], 'js=%s' % p['js'], 'n=%d fails=%d' % (p['n'], p['fails']), p['top_fresh'])
    sys.exit(1 if drift else 0)
except SystemExit:
    raise
except Exception as e:
    print('ERROR: %s: %s' % (type(e).__name__, e))
    sys.exit(2)

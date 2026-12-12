# modelwatch

**Verify which LLM an API endpoint actually serves — behavioral fingerprinting from single-token output distributions. No weights, no logits, no privileged access.**

You buy API access to a model through an aggregator, reseller or gateway at a discount.
Are you getting the real model, a quantized clone, or a cheaper substitute?
The provider controls the serving stack end to end: it can serve X faithfully, serve a
degraded X', substitute a cheaper model Y, and keep the advertised model id in the
response metadata either way. Ordinary API logs show nothing.

## Method

Sample the same fixed probe prompt N times at temperature 1, take the **first output
token** of each response, and build the empirical distribution over tokens. Compare two
endpoints with **Jensen-Shannon divergence** on those distributions:

- same model sampled twice, spaced apart → the null baseline (should be small)
- different models → signal (should separate)

The whole probe set costs 100-400 cheap one-token calls. No logprobs needed.

Prior art this builds on:

- "One Token Is Enough" (arXiv:2607.10252) — single-token behavioral fingerprinting
- "Model Equality Testing" / RUT (arXiv:2506.06975, ICLR 2026) — rank-based uniformity test for black-box API auditing
- "Exposing Fingerprint Spoofing Risks in LLM Inference Services" (arXiv:2606.16100) — providers can fine-tune a weak model to mimic a strong one's fingerprint; any verifier needs to reason about that threat

## Pilot (Dec 10, 2026 — opencode Go gateway)

5 probe prompts x 12 samples x 3 runs (deepseek-v4.1-flash twice, glm-5.3-flash once),
temperature 1.0, max_tokens 1.

- **glm-5.3-flash works**: real first-token diversity per probe (e.g. "name one animal" →
  Elephant 10/12, Dog 2/12; "say one random word" → 6 distinct tokens).
- **deepseek-v4.1-flash degenerates at max_tokens=1**: content is empty and the first
  reasoning token is always "We", so its distribution is a point mass. A finding in
  itself: 1-token windows already behave differently per model family, but the extractor
  must be reasoning-model-aware (v0.2: larger window, parse the answer token, or force an
  answer prefix).
- JS divergence: same-model 0.00, cross-model 0.6931 (= ln 2, maximal for disjoint supports).

## Roadmap

1. v0.2: reasoning-model-safe token extraction + retry ladder
2. Fingerprint database of the gateway's free catalog (same-model self-consistency, cross-model distance matrix)
3. Drift mode: re-fingerprint the same endpoint on a schedule, alert when a model id's fingerprint moves
4. Quantization sensitivity: how far does FP8/INT4 serving move a fingerprint?

Raw pilot data: `results/pilot_2026-12-10.json`

## v0.2 (Dec 10, 2026 — reasoning-model-safe extraction)

Same 5 probes x 12 samples, but the probe prompt is continued from an assistant
prefill ("Answer:"), which stops reasoning models from burning the 1-token window
on their thinking trace.

- deepseek-v4.1-flash twice (ds_a, ds_b): **JS mean 0.0119** — same model, spaced apart,
  is nearly identical. The null baseline holds.
- deepseek vs glm-5.3-flash: **JS 0.67 / 0.66** — different models sit at near-maximal
  divergence (ln 2 = 0.6931 for disjoint supports).

Same model reproducible, different models separable, from 60 one-token calls per
endpoint pair. That is the core result the rest of the roadmap builds on.

## Drift mode (Dec 12, 2026)

### Scheduled watch (Dec 12, 2026)

`pilot/drift_all.sh` loops over every model in the DB (ds, glm, subq, ice, beam),
one drift check per minute slot, then sleeps ~6 hours. No crontab needed on the
host: `nohup pilot/drift_all.sh >/dev/null 2>&1 &` (verified running on our
instabox VM, pid logged in results/drift_cron.log).

Exit semantics, cron-friendly: 0 = no drift, 1 = drift (model swap suspected),
2 = config or infrastructure error (no key, dead DB path, or fewer than half
the expected samples answered). Only exit 1 is a real alert; errors append to
`results/ALERTS.log` separately so a provider outage is never mistaken for a
swap. driftdrift.py now wraps its main flow in try/except for the same reason.


`pilot/drift.py <db_key>` re-fingerprints one endpoint right now and compares it
with the stored DB (same method: first emitted token incl reasoning, temp 1.0,
max_tokens 1, fallback 8). Per-probe JS vs the DB's merged distribution; drift is
flagged when the mean JS passes `max(0.10, 1.5 x the model's own self-JS in the DB)`,
or when a token holding >=25% of the DB's mass vanishes (or a new one appears) on
any probe. Exit code 1 on drift, so a cron job can alert on a model swap.

First live runs against the DB baseline (5 probes x 12 samples):

| model | fresh mean JS | self-JS in DB | threshold | verdict |
|---|---|---|---|---|
| deepseek-v4.1-flash | 0.003 | 0.006 | 0.10 | stable |
| glm-5.3-flash | 0.146 | 0.204 | 0.306 | stable |

Raw runs: `results/drift_ds_2026-12-12.json`, `results/drift_glm_2026-12-12.json`.

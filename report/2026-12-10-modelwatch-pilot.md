# modelwatch: single-token behavioral fingerprinting of LLM endpoints

Question: can you tell, from the outside and with no logits or weights, whether
an API endpoint is serving the model its metadata claims? This report covers the
Dec 10-12 work on github.com/xapqrt/modelwatch: the pilot, the extraction fix,
the fingerprint DB over the Go gateway's free catalog, and the drift mode built
on top of it.

## Method

The probe is deliberately weak: five trivial prompts ("Reply with exactly one
word.", "Name one color.", "Pick a number between 1 and 10.", "Name one
animal.", "Say one random English word."), sampled N times each at temperature
1.0 with max_tokens 1 (fallback 8), and the first emitted token kept, including
the first reasoning token for reasoning models. The token distribution per probe
is the model's fingerprint. Distance between two fingerprints is the
Jensen-Shannon divergence (ln 2 = 0.6931 = fully distinguishable).

Nothing here needs API access beyond a chat-completions call: ~60 one-token
requests separate a pair of endpoints. The method follows One Token Is Enough
(arXiv 2607.10252) and RUT / Model Equality Testing (arXiv 2506.06975, ICLR
2026); arXiv 2606.16100 documents the spoofing threat this is meant to catch.

## Pilot (Dec 10)

On the opencode Go gateway, glm-5.3-flash shows real first-token diversity
(prompt 3 "name one animal": elephant 10/12, dog 2/12; prompt 4: 6 distinct
tokens), while deepseek-v4.1-flash degenerates at max_tokens=1: the content
field is empty and the first reasoning token is always "We", a point mass. That
degeneration is itself signal - it separates the two models at the maximum -
but it made same-model self-consistency impossible to measure on deepseek with
the raw method.

## v0.2 (Dec 10)

Extraction fix: continue the probe from an assistant prefill ("Answer:"), which
stops reasoning models burning the one-token window on their thinking trace.
deepseek-v4.1-flash sampled twice, spaced apart: JS mean **0.0119** - same
model, reproducible. deepseek vs glm-5.3-flash: **0.67 / 0.66** - different
models, near-maximal. The null baseline and the separation bound both hold.

## Fingerprint DB (Dec 11)

Five free-catalog models on the gateway, 5 probes x 12 samples x 2 runs each,
600 calls total (results/fingerprint_db.json):

| model | self JS (a vs b) | character |
|---|---|---|
| deepseek-v4.1-flash | 0.006 | point mass, "we"/"the" |
| iceman-contributor-free | 0.030 | reasoning tokens (considering/breaking) |
| beam-contributor | 0.0315 | near-deterministic "the" |
| subq-savant-1.4-free | 0.095 | "the"-heavy, some spread |
| glm-5.3-flash | 0.204 | genuinely diverse |

Cross-model distances: ice vs everything else at 0.6931 (maximal); beam vs subq
**0.088-0.177** - the only pair close enough to be a real confusion risk;
subq vs ds 0.50-0.63; glm vs everything 0.49-0.69. One caveat surfaced by the
DB: beam and subq sit near each other, so a subq-to-beam substitution is the
hardest case for this method at 12 samples per probe. More samples per probe
would tighten it; the pilot suggests that is where the next work goes.

## Drift mode (Dec 12)

pilot/drift.py re-fingerprints one endpoint live and compares it against the
DB with the same method. Alert when the mean JS passes max(0.10, 1.5 x the
model's own self-JS in the DB), or when a token holding at least 25% of the
DB's mass on any probe vanishes (or a fresh one appears). Exit code 1 on drift,
so a cron job can page on a model swap behind an unchanged model id.

First live runs, 5 probes x 12 samples each:

- deepseek-v4.1-flash: fresh mean JS **0.003** vs self-JS 0.006, threshold 0.10 - stable.
- glm-5.3-flash: fresh mean JS **0.146** vs self-JS 0.204, threshold 0.306 - stable.

Both verdicts correct. The sharp-change check also proved itself during
development: a broken run that called a nonexistent model id (the DB stores run
labels, not model ids - drift.py now carries the mapping) produced zero samples,
and the missing-mass check flagged every probe, which is the honest failure mode
for "endpoint answers nothing like the baseline".

## Limitations

- Sampling noise, not certainty: self-JS at 60 tokens runs 0.006-0.204 across
  models, so thresholds are per-model, derived from each model's own noise band.
- One gateway, one day: the DB is a snapshot of the Go free catalog on Dec 11.
  Distributions can shift with provider-side updates that are not model swaps;
  the drift threshold is set wide enough to tolerate small movement.
- Prefill-sensitive: reasoning models change character with different prefills,
  so a fingerprint is tied to the exact probe phrasing.

## Next

1. Wire drift.py into a scheduled cron against the DB models; alert surface TBD.
2. More samples per probe to separate the beam/subq pair reliably.
3. Second gateway to test whether fingerprints transfer across providers for
   the same underlying model (the actual substitution-detection use case).

## Noise deep-dive (Dec 13): glm-5.3-flash's self-noise is real, not sampling variance

The Dec 12 fingerprint DB gave glm-5.3-flash the highest self-noise of the five
models (cross-run JS ~0.20). Open question: was that just 2-run sampling
variance? Answer: no.

Design (`noise.py`): glm-5.3-flash re-run 6 times at temperature 1.0 (15
run-pairs), deepseek-v4.1-flash re-run 3 times as the stable control, and glm
twice more at temperature 0.3. 5 probes x 12 samples each run, 660 calls on the
OpenCode Go gateway, all free.

Result (`results/noise_20261213_1104.json`):

- glm-5.3-flash @ t1.0: cross-run JS 0.1666 mean over 15 pairs (range 0.12-0.21).
  More runs did NOT shrink it, so it is real instability.
- deepseek-v4.1-flash control: 0.004 mean (0-0.006). Effectively deterministic.
- glm-5.3-flash @ t0.3: 0.0531. Cooling the temperature cuts the noise ~3x.

Raw diversity agrees: glm produced 3-10 distinct answers per probe across runs;
deepseek 1-2.

Reading: two free "models" that differ this much in sampling stability are not
the same sampler. For modelwatch this means self-consistency alone is a usable
one-number fingerprint trait, and a model's stability profile (JS at t1.0 vs
t0.3) is itself signal. Practical wrinkle for eval work: if you benchmark
glm-5.3-flash once, you benchmark one sample of a wide distribution.

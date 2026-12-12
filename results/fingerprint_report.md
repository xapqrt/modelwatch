# modelwatch fingerprint DB

Method: single-token sampling (first emitted token incl reasoning), temperature 1.0, max_tokens 1 (fallback 8). 12 samples per probe, 5 probes, 10 runs.

| model | runs | self JS (same model, a vs b) | top tokens (merged) |
|---|---|---|---|
| glm | glm_a/glm_b | 0.2042 | one 38%,hello 25%,the 17% | blue 75%,simple 12%,red 8% | just 29%,7 29%,pick 21% | elephant 62%,simple 17%,dog 8% | one  |
| subq | subq_a/subq_b | 0.0949 | the 92%,we 4%,ok 4% | the 62%,blue 21%,red 8% | the 92%,we 4%,7 4% | cat 50%,the 33%,we 8% | the 58%,lantern 17%,we 17% |
| ice | ice_a/ice_b | 0.03 | **considering 41%,**deciding 27%,**breaking 14% | **breaking 100% | **picking 67%,**choosing 33% | **breaking 90%,**choo |
| beam | beam_a/beam_b | 0.0315 | the 88%,we 12% | the 92%,we 8% | the 92%,we 8% | the 92%,we 8% | the 88%,we 8%,user 4% |
| ds | ds_a/ds_b | 0.006 | we 96%,the 4% | we 100% | we 100% | we 100% | we 100% |

## cross-model JS (lower = more similar; ln(2) = 0.6931 = fully distinguishable)

- beam vs subq: 0.1177
- ds vs subq: 0.5006
- beam vs ds: 0.56
- glm vs subq: 0.5687
- beam vs glm: 0.623
- ds vs glm: 0.6744
- glm vs ice: 0.6931
- ice vs subq: 0.6931
- beam vs ice: 0.6931
- ds vs ice: 0.6931

## day-2 addendum: the beam/subq confusable pair (Dec 12)

8 NEW diverse probes (book word, punctuation, element, country, programming language, rhyme, alphabet letter, emotion), 12 samples each, 2 runs per model = 384 calls.

| pair | self JS | cross JS (mean) |
|---|---|---|
| beam (x vs y) | 0.0284 | |
| subq (x vs y) | 0.0571 | |
| beam vs subq | | 0.1187-0.1676 (4 combos) |

The pair stays confusable on every new probe (per-probe 0.0017 to 0.31; punctuation probe nearly identical at 0.0017). Everything else in the DB sits at 0.5-0.69. Two differently-named free models producing near-identical first-token distributions across diverse prompts is consistent with a shared base or a silent rebrand. That is exactly the failure mode modelwatch exists to catch.


## day-2 addendum: the beam/subq confusable pair (Dec 12)

8 NEW diverse probes (book word, punctuation, element, country, programming language, rhyme, alphabet letter, emotion), 12 samples each, 2 runs per model = 384 calls.

| pair | self JS | cross JS (mean) |
|---|---|---|
| beam (x vs y) | 0.0284 | |
| subq (x vs y) | 0.0571 | |
| beam vs subq | | 0.1187-0.1676 (4 combos) |

The pair stays confusable on every new probe (per-probe 0.0017 to 0.31; punctuation probe nearly identical at 0.0017). Everything else in the DB sits at 0.5-0.69. Two differently-named free models producing near-identical first-token distributions across diverse prompts is consistent with a shared base or a silent rebrand. That is exactly the failure mode modelwatch exists to catch.

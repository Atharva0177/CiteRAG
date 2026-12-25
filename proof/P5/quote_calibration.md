# P5-T04 — Quote-threshold calibration (D-P5-02)

**Date:** 2026-12-23 · **Owner:** Atharva · **Branch:** `feat/p5-t02-metrics`
**Result:** threshold **92 RETAINED**, version pin **`p5-t04-v1`**, pinned in
[`config/verification.yaml`](../../config/verification.yaml).

## Method

Labeled pairs built offline (no hosted calls) from the live 100-question corpus
run (eval_runs row 21, git `099a2d8`) + PG chunk texts, scored with the exact
production matcher (`apps/api/verifier/quotes.py`: NFKC + casefold + whitespace
collapse, `partial_ratio` × 100). Builder: `storage/p5_quote_build.py`
(gitignored); dataset committed as [`quote_pairs.jsonl`](quote_pairs.jsonl),
**sha256 `fa427e00e7c8ba96ee32db0f0fa6286b43c98081deb4fbf7e8266a0625495426`**
(= `corpus_sha256` in [`quote_selection.json`](quote_selection.json)).

**443 pairs — 363 valid / 80 invalid:**

| Category | n | Label | Construction |
|---|---|---|---|
| verbatim-recorded | 103 | valid | recorded run quotes with gate ratio 100 (deduped vs gold) |
| gold-verbatim | 74 | valid | gold quotes ratio ≥ 99.99 (deduped) |
| gold-high | 19 | valid | gold quotes ratio 92–99.99 (non-verbatim but true) |
| multilingual-hi / -mr | 6 / 8 | valid | gold Devanagari + Marathi quotes |
| normalization-{case,whitespace,nbsp,fullwidth,ligature} | 25 × 5 | valid | adversarial NFKC-invariant transforms of sampled quotes; each variant must score identically to its base (0 invariance failures) |
| truncation | 19 | valid | word-prefix substrings of true quotes |
| over-25-words | 9 | valid | >25-word chunk prefixes (structural pre-filter applies in prod; documents matcher behavior) |
| wrong-block | 37 | invalid | true quote vs a sibling chunk of the same document |
| near-copy-word / -both | 22 / 17 | invalid | single-token mutations (word swap, number swap, both) of short quotes |
| fabricated-crossdoc | 4 | invalid | sentences spliced from two documents |

## Selection rule and result

Stated rule (module `packages/eval/calibrate_quotes.py`, mirrored in the
config): **argmin (false_accepts, false_rejects, |t − incumbent|)** — false
accepts dominate (FR-VER-2 / D-F08: a paraphrase accepted as verbatim is the
costly failure); incumbent proximity breaks ties so the frozen default is kept
unless evidence strictly Pareto-dominates it; the incumbent must sit on the
curve. Candidates: config-range ends (1, 100) + midpoints of observed ratio
clusters + incumbent (98 candidates).

At **t = 92: 0 false accepts, 0 false rejects** (precision = recall = 1.0 on
the labeled set). The (0, 0) plateau spans **[92.0, 92.78]** only; the next
candidate (93.93) already false-rejects the lowest valid pair. Below 92 the
false-accept count climbs monotonically (91.79 → 1, 91.50 → 2, …, 88.30 → 16).
92 is retained by the proximity tie-break (unique optimum region contains it).

**Separation gap: (91.8, 93.75)** — highest hard-invalid ratio 91.8
(`gold-final-v1-024-nc-word`, near-copy), lowest valid ratio 93.75
(`gold-final-v1-029`, gold-high). Full curve: [`quote_threshold_curve.csv`](quote_threshold_curve.csv).

## Production evidence from the live run

- **7 removed claims** (gate ratios 34.8–91.4) were model **paraphrases/composites**:
  their gold quotes score 95–100 against the gold chunks, so removal was correct
  per FR-VER-2. Lowering the threshold to re-admit them would accept paraphrase
  as verbatim — the exact false-accept risk the rule puts first.
  The removed quote strings are **not recoverable** from persisted artifacts
  (answer_json is post-regeneration; verifier records keep verdicts only) —
  logged as findings, not hard labels.
- **6 recorded low-ratio rows** are multi-chunk citation siblings (quote true in
  a sibling chunk; gate passes on best-of-cited) — gray, excluded from labels.
- **11 low-ratio gold rows** are gray: 9 markdown-escape artifacts (`\%`, `\$`,
  `\&` — frozen-gold export artifact; NFKC does not strip backslashes) and 2
  chunk misattributions (items 059/002 — quote lives in doc 1 `chunk-0000`,
  gold cites `table-part-12-0`, ratio 46.8). The misattributions feed the
  **P5-T01 owner review**; the escapes are a gold-cleanup/normalization
  follow-up (out of scope here — recorded quotes contain no escapes, so the
  production gate never sees them).

## Matcher limitations (documented, not threshold-fixable)

33 constructed invalid candidates scored **≥ 92** and were excluded from hard
labels (a threshold cannot separate them; the LLM entailment stage is the
second line of defense per the FR-VER-2 stage order): 17 near-copy-number
(single-digit edits on long quotes), 10 negation (single `not` insertion dents
long quotes < 8 points), 3 near-copy-word, 3 wrong-block (shared boilerplate
windows). Recorded in `storage/p5_quote_findings.json` (builder output).

## Regression and verification

- [`quote_regression_cases.jsonl`](quote_regression_cases.jsonl): boundary band
  ±3 around 92 is **empty** (wide gap) — the artifact falls back to the closest
  pair per side: invalid 91.8 (must stay rejected) and valid 93.75 (must stay
  accepted). Replayed at the pinned threshold by
  `tests/test_quote_matcher.py::test_regression_cases_replay_at_pinned_threshold`.
- `tests/test_calibrate_quotes.py`: 15 offline tests (scoring, sweep mechanics,
  candidates, selection rule incl. safety-first ordering and incumbent-required
  ValueError, band extraction, loader, byte-stable writers).
- `config/verification.yaml` loader now **requires threshold + version together**
  (P5-T04, mirroring `config/retrieval.yaml` / D-P5-01) — an unversioned pin fails closed.
- The 7 failed-quote fixtures from the live run remain rejected at 92 by
  construction (ratios 34.8–91.4 < 92); no failed-quote claim becomes displayable.

## Limitations and reversal triggers

- Invalid anchors are synthetic constructions bounded below by the ≥ 92 scoping
  rule; production removed-claim ratios (the real paraphrase distribution)
  corroborate but are not hard labels (unrecoverable quote text).
- Escape-artifact gold rows are excluded from valid labels — if gold cleanup
  lands, they join the set at rebuild.
- **Reversal trigger (D-P5-02):** parser/chunking/normalization/retrieval or
  reranker changes, or a gold-set revision, require fresh recalibration and a
  full applicable evaluation run. Threshold or version changes are
  eval-run-triggering (DECISION.md change control).
- Confirmation live 100q re-run with the pinned config: pending (new eval_runs
  row; config hash/git SHA to be attached to the D-P5-02 resolution).

## Artifacts

- [`quote_threshold_curve.csv`](quote_threshold_curve.csv) — 98 candidates × FA/FR/precision/recall/f1
- [`quote_selection.json`](quote_selection.json) — selection + rule + pairs sha256 + counts
- [`quote_regression_cases.jsonl`](quote_regression_cases.jsonl) — boundary fixtures
- [`quote_pairs.jsonl`](quote_pairs.jsonl) — full labeled dataset (443 rows)
- Module: [`packages/eval/calibrate_quotes.py`](../../packages/eval/calibrate_quotes.py)
- Tests: [`tests/test_calibrate_quotes.py`](../../tests/test_calibrate_quotes.py),
  [`tests/test_quote_matcher.py`](../../tests/test_quote_matcher.py)

---

## Addendum — rev-3 gold recalibration (2026-12-25, D-P5-06 trigger)

The D-P5-02 reversal trigger fired: the gold set was revised (rev 3, D-P5-06 —
14 citation-source revisions; items 002/059 chunk misattributions fixed). Fresh
recalibration ran offline (no hosted calls) with the same builder/matcher/
selection rule.

- **Inputs:** gold rows rebuilt from the rev-3 frozen file
  (`packages/eval/gold/final_v1.jsonl`, sha `af5fdfbe…98bc42`) joined to the
  row-21 corpus by `item_id`; recorded/removed rows unchanged (they describe
  model output, not labels). Collector: `storage/p5_quote_collect_rev3.py`
  (gitignored); builder rerun via `P5Q_DATA/P5Q_PAIRS/P5Q_FINDINGS` overrides.
- **Dataset: 447 pairs — 367 valid / 80 invalid**, committed as
  [`recal_v3/quote_pairs.jsonl`](recal_v3/quote_pairs.jsonl),
  **sha256 `7b09749b82e7ce34b061606e87e0bd0f6199112f0cfa000546cdd40b9ceb2144`**
  (= `corpus_sha256` in [`recal_v3/quote_selection.json`](recal_v3/quote_selection.json)).
  vs 4 (+4 valid): twin-expansion/narrative quotes from 052/065/086 and the
  corrected 002/059 source rows.
- **Result: threshold 92 RETAINED** (`kept_incumbent: true`). At t = 92:
  **0 false accepts, 0 false rejects** — precision = recall = f1 = 1.0 on the
  rev-3 labeled set. The 002/059 misattributions that sat at ratio 46.8 in v1
  are gone (rev-3 cites the chunk that actually contains the quote); the
  remaining gold rows below 92 are the same markdown-escape artifacts
  (`\%`, `\$` — 14 gray rows incl. twin duplicates), excluded per the v1 rule.
- **Gray exclusions: 20** (14 low-ratio gold escape-artifact rows + 6 recorded
  multi-chunk siblings — unchanged populations). **Matcher limitations: 33**
  (identical construction set, all still ≥ 92 — the LLM entailment stage
  remains the second line of defense). **Unrecoverable removed quotes: 7**
  (same row-21 removals). Findings: `storage/p5_quote_findings_rev3.json`
  (gitignored builder output).
- **Regression band ±3 around 92: empty** — artifacts fall back to the closest
  pair per side, replayed by the existing pinned-threshold test.
- **Version/pin:** the recalibration run is labeled **`p5-t04-v2`** (artifacts
  under [`recal_v3/`](recal_v3/)); the production pin in
  [`config/verification.yaml`](../../config/verification.yaml) **stays
  `p5-t04-v1` / 92** — threshold, matcher, and config are byte-identical, so
  no change-control bump and no test-pin change (the rev-3 dataset supersedes
  the v1 pairs only as *evidence*, not as a config change).
- v1 artifacts at the repo `proof/P5/` root are untouched (historical
  provenance of the row-21 calibration); rev-3 artifacts live in
  [`recal_v3/`](recal_v3/).
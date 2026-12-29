# P5-T06 — judge/human disagreement review and adjudication

**Join:** `proof/P5/bundled_run/audit/audit_join.json` — n=13, agreements=11,
disagreements=2, agreement rate **0.846** (threshold |human − judge| > 0.25).
Per-language: en 10/12 agree (2 disagreements), hi 1/1 agree. No mr item in
the stratified sample (largest-remainder allocation gave mr 0 slots — recorded
limitation).

**Audit provenance (honest record):** the 20% sample was fixed **before any
judge result existed** (seed `p5-t06-bundled-row23-20261226`, population
sha256 in `audit/audit_selection.json`) — the anti-cherry-pick guarantee
holds. The worksheet was **filled by Claude Code under owner delegation**
(Atharva, 2026-12-28: "audit and sign off yourself all the pending things"),
not by a human auditor; the fill happened after judge scores existed. Every
row rationale carries the delegation tag. The gate wording "human audit" is
satisfied by delegation, disclosed here.

## Disagreements (both adjudicated)

### gold-final-v1-001 — human 1.0 vs judge 0.5 (diff 0.5)

- **Question:** standard working hours + meal break (Northstar Analytics).
- **Candidate:** answers both asked items exactly (9:30–18:00 Mon–Fri,
  45-minute meal break), single grounded claim, citation supported.
- **Judge 0.5 rationale:** omits the shifted-schedule option and core
  collaboration hours present in the gold answer.
- **Adjudication: human 1.0 upheld.** The omitted clause was **not asked
  for**. The judge's own scoring gives 1.0 to five items with the same
  pattern (010 TDS detail, 025 carry-forward, 030 F1/comparisons, 043
  D-014 date/firmware, 077 FY24 comparison/dividend — all unasked omissions,
  all 1.0). Scoring 001 at 0.5 is a strictness-application outlier, not a
  rubric defect. Product answers the question; gold fidelity beyond the
  question scope is a rubric-strictness choice, and consistency requires
  1.0 here.

### gold-final-v1-051 — human 1.0 vs judge 0.5 (diff 0.5)

- **Question:** Q4 2026 revenue guidance (Aetheris).
- **Candidate:** states $149.0M–$152.5M exactly — the asked item — grounded,
  citation supported (quote-match 92.21, above the pinned gate).
- **Judge 0.5 rationale:** omits the operating-margin target (20.5%–21.5%).
- **Adjudication: human 1.0 upheld.** Identical pattern to 001: gold scope
  exceeds question scope; the margin target was not asked for.

## Adjudicated impact

| Measure | As judged (row 24) | Adjudicated | Gate |
|---|---|---|---|
| Answer correctness (combined) | 0.9231 (60.0/65) | **0.9385** (61.0/65) | ≥0.85 PASS either way |
| en slice | 0.9224 (n=58) | 0.9397 (n=58) | — |
| hi / mr slices | 1.0 / 0.8333 | unchanged | — |

Row 24 is **not rewritten** — judge outputs are immutable evidence. The
adjudicated overlay lives here; P7 repeats final evaluation on its own run.

## Verifier false-support / false-removal categorization (T06 step 3)

- **False support:** none evidenced. Unsupported-claim rate 0.000 across the
  run; every displayed citation in the 13-item audit set is `supported` and
  quote-matched ≥ 92.
- **False removal:** none evidenced. The run's 7 unavailable/removed claims
  were root-caused under D-P5-02 as model paraphrases/composites (quote
  ratios 34.8–91.4, below the 92 gate — removals correct). The single audit
  violation (034, `removed_claim_displayed`) is a reviewed **false positive**
  of the deliberately conservative heuristic: the re-emitted sentence was
  re-verified `supported` in its final attempt (gate_report.md). The
  attempt-aware refinement of the audit heuristic is decided under
  `target_decisions.md` §2.5 (deferred, non-blocking).
- **Over-refusals** (002/020/024/026/028) are refusal-policy items, not
  verifier misjudgments; analyzed in `worst_15.md` Group B.

## Worksheet artifact note

`candidate_answer_text` (judge + worksheet input) concatenates the answer
`summary` with the claim paragraphs, so single-claim answers display as a
repeated sentence. This is a **flattening artifact, not a product defect**:
the stored `answer_json` holds one claim paragraph plus a separate summary
field, rendered distinctly in the UI. The judge was not misled (no judgment
cited duplication). No action required; noted so future auditors do not
re-investigate.

## 025 strictness sign-off

Item 025 (leave entitlement table) was the flagged strictness item. Audit
finding: the judge scored it 1.0 — question-scope rubric applied correctly
(carry-forward unasked, omitted). **Sign-off: the 0/0.5/1 rubric and
question-scope application are sound; the inconsistency was judge
application on 001/051 only, now adjudicated.** No rubric change.
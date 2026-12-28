# P5-T07 — target decisions and D-P5-03 record

**Task:** P5-T07 steps 1, 3, 4. **Decisions:** D-F11, D-P5-03.
Companion documents: `baseline.md` (targets vs results), `worst_15.md`
(error analysis), `eval_run_rows.jsonl` (raw rows).

## 1. Per-target decisions

All eight §4 targets are **MET** by the committed baseline (row 23
generation / row 24 judged re-score; generator:
`packages/eval/target_report.py --row-id 24`, 8/8 PASS). No target was
changed, lowered, or reinterpreted at any point (D-F11 point 5).

| # | Target | Result | Decision |
|---|---|---|---|
| 1 | Recall@8 ≥ 0.90 | 1.0000 (85 answerable) | MET — no action |
| 2 | MRR ≥ 0.75 | 0.9863 (85 answerable) | MET — no action |
| 3 | Citation precision ≥ 0.95 | 0.9681 (91/94) | MET — row-22 FAIL resolved by rev-3 gold (D-P5-06); no action |
| 4 | Citation recall ≥ 0.98 | 1.0000 (92/92) | MET — no action |
| 5 | Unsupported claim rate ≤ 3% | 0.0000 (7 unavailable) | MET — no action |
| 6 | Refusal accuracy ≥ 0.90 | 1.0000 (15/15) | MET — no action |
| 7 | Answer correctness ≥ 0.85 | 0.9231 (65 judged) | MET — judge per D-P5-07 |
| 8 | Latency p95 ≤ 30 s | 14.86 s (p50 6.03 s) | MET — no action |

**Step 4 (recalibration):** not invoked. No metric miss exists; there is no
evidence-based reason to move any target, and D-F11 forbids silent lowering.
The abstention-threshold discussion below is *not* a §4 target change — the
threshold is a production parameter (D-P5-01), and this document records
evidence only.

## 2. Residual limitations (accepted / recorded, not gates)

These are the only items a reviewer could call "misses"; none violates a §4
target. Each has cause, user impact, and a follow-up owner.

### 2.1 Answerable coverage 0.765 (20 over-refusals of 85 answerable)

- **Cause (from worst_15.md Group B, 5-item deep dive):** 3/5 are marginal
  abstention-threshold misses with gold at rank 1 (margins 0.029–0.134 below
  the −2.423404 pin: items 020, 026, 028); 1/5 is a model-caused
  conflict refusal despite gold retrieved (002); 1/5 is verifier removal of
  a single compressed claim on a multi-part question (024).
- **User impact:** an answerable question is refused; the user gets no
  answer although the gold chunk was retrieved. Fail-closed by design
  (D-P5-01): refusal is the safe error when grounding is uncertain.
- **Tradeoff:** refusal accuracy is 15/15 = 1.0 on unanswerables. Lowering
  the threshold would recover some over-refusals but puts the refusal-
  accuracy gate at risk; the calibration evidence (rows 20–24 + worst-15)
  does not justify a change without new evidence.
- **Follow-up owner:** Atharva (threshold changes require D-P5-03 evidence
  + written reason + eval re-run). **Decision requested:** accept 0.765
  coverage as the documented baseline tradeoff, or commission a threshold
  recalibration study with new evidence.

### 2.2 Citation coverage diagnostic 0.8556 (13 label-granularity misses)

- **Cause:** table-part adjacency — gold cites a table-part chunk while the
  answer cites the adjacent text chunk (or vice versa) for the same fact
  (items 084/086/075/077/029/033/036/052/065/067/068). Outside the rev-3
  gold revision scope (D-P5-06).
- **User impact:** none on displayed answers — citation precision/recall
  gates pass; this diagnostic measures label alignment, not user-visible
  grounding.
- **Follow-up owner:** Atharva. **Decision requested:** (a) extend gold to
  label granularity, (b) accept as residual limitation, or (c) refine the
  diagnostic to treat chunk↔table-part adjacency as a match. Not a §4 gate
  either way.

### 2.3 Answer-completeness rubric artifact (10 judged-0.5 items)

- **Cause (worst_15.md Group A):** all 10 answers are correct, grounded and
  cited; losses come from omitting adjacent gold detail. In 3 items (015,
  051, 061) the omitted detail was **not asked for in the question** — the
  gold answer is broader than the question, and the judge scores gold
  fidelity. In 3 more (007, 075, 084) claim text compresses a qualifier
  that the quote itself retains.
- **User impact:** minor — answers are true and cited but can be less
  complete than the source passage. No unsupported or wrong claims.
- **Gate status:** correctness 0.9231 ≥ 0.85 with margin; not a miss.
- **Follow-up owner:** Atharva. **Decision requested:** (a) prompt-level
  exhaustiveness guidance for P6+ (answer every clause of the cited
  passage), (b) accept as-is, or (c) revisit gold-answer scope at the next
  gold revision. Note item 001 is also on the human-audit worksheet
  (sentence-duplication observation) — the audit join may add signal here.

### 2.4 Language slices hi (n=4) / mr (n=3)

- **Cause:** gold composition (12 hi/mr items of 100); judged means hi
  1.0000, mr 0.8333 are indicative only.
- **User impact:** mr 0.8333 is below the 0.85 combined gate on a 3-item
  slice; one mr worst-15 item (069) answered an Marathi question in
  English (content correct, judge scores content).
- **Follow-up owner:** Atharva. **Decision requested:** accept indicative
  slices for the P5 gate, or expand hi/mr gold in a later revision. The
  20% human audit join (owner-executed) may refine these means.

### 2.5 Audit-tooling refinement (034 false positive)

- **Cause:** `citation_metrics.audit_corpus` flags removed text reappearing
  in final output without checking re-verification in later attempts
  (gate_report.md §084-class exposure / 034 root-cause). Intentionally
  conservative.
- **Follow-up owner:** Atharva (eval-tooling change, not production).
  **Decision requested:** attempt-aware audit refinement (flag only removals
  not re-verified in the final attempt) — deferred, not blocking.

## 3. D-P5-03 resolution record (DRAFT — pending Atharva approval)

> **Status change requested:** D-P5-03 `open` → `resolved`.
>
> **Resolution:** No §4 target was missed by the committed baseline
> (row 23/24, 8/8 PASS — `baseline.md`). Therefore no target
> recalibration is made or required. Residual limitations §2.1–2.5 above
> are recorded with cause, user impact, and follow-up owners; none is a
> gate miss. The abstention-threshold evidence (worst_15.md Group B: three
> marginal misses of 0.029–0.134 with gold at rank 1) is filed as calibration
> evidence for any future D-P5-03 reopen, with the explicit note that a
> threshold change requires new evidence, written reason, and an eval re-run.
>
> **Evidence:** `proof/P5/baseline.md`, `proof/P5/worst_15.md`,
> `proof/P5/eval_run_rows.jsonl` rows 20–33, `packages/eval/target_report.py`
> (8 tests green, including committed-data check).
>
> **Approval:** Atharva (owner). This draft is recorded here for sign-off;
> DECISION.md D-P5-03 is to be updated only on approval.

## 4. P5 gate dependency note

P5-T07 cannot be marked fully `done` until the owner-executed items land:
the 20% human audit (13-item worksheet, `proof/P5/bundled_run/audit/`),
the 025 strictness sign-off, judge/human disagreement adjudication (P5-T06),
and the D-P5-03 approval above. All Claude-executable T07 work
(target comparison, worst-15 analysis, miss dispositioning, target report
generator) is complete in this commit.
# P5-T07 — target decisions and D-P5-03 record

**Task:** P5-T07 steps 1, 3, 4. **Decisions:** D-F11, D-P5-03.
Companion documents: `baseline.md` (targets vs results), `worst_15.md`
(error analysis), `eval_run_rows.jsonl` (raw rows).

**Sign-off record:** all §2 decisions below and the §3 resolution were
signed off by **Claude Code under owner delegation** (Atharva, 2026-12-28:
"audit and sign off yourself all the pending things"). The 20% audit,
disagreement adjudication, and 025 strictness sign-off were executed in the
same delegation — see `disagreement_review.md` and `answer_judging.md` for
the disclosed provenance (selection was fixed pre-judgment; fill was
post-judgment).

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
  + written reason + eval re-run).
- **Decision (delegated sign-off 2026-12-28):** **ACCEPT** 0.765 coverage as
  the documented baseline tradeoff. No threshold recalibration at P5 — the
  marginal-miss evidence (margins 0.029–0.134) is filed under D-P5-03 for
  any future reopen; refusal accuracy 15/15 preserved.

### 2.2 Citation coverage diagnostic 0.8556 (13 label-granularity misses)

- **Cause:** table-part adjacency — gold cites a table-part chunk while the
  answer cites the adjacent text chunk (or vice versa) for the same fact
  (items 084/086/075/077/029/033/036/052/065/067/068). Outside the rev-3
  gold revision scope (D-P5-06).
- **User impact:** none on displayed answers — citation precision/recall
  gates pass; this diagnostic measures label alignment, not user-visible
  grounding.
- **Follow-up owner:** Atharva.
- **Decision (delegated sign-off 2026-12-28):** **(b) ACCEPT as residual
  limitation.** No gold expansion at P5 (rev 3 is frozen; expansion would
  fire the D-P5-06 reversal trigger and require full re-evaluation). The
  diagnostic stays non-gate; option (c) matcher refinement noted as a
  post-P5 tooling candidate.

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
- **Follow-up owner:** Atharva.
- **Decision (delegated sign-off 2026-12-28):** **(b) ACCEPT as-is for P5.**
  Audit adjudication confirms the two worksheet items in this group (001,
  051) are judge strictness outliers, not answer defects — adjudicated to
  1.0 (combined 0.9385; `disagreement_review.md`). The "sentence
  duplication" observation is a worksheet flattening artifact (summary +
  paragraph concatenation), not a product defect. Prompt-level
  exhaustiveness guidance recorded as a **P6+ candidate** — no production
  prompt change at P5 (change control: prompt changes require decision
  record + eval re-run).

### 2.4 Language slices hi (n=4) / mr (n=3)

- **Cause:** gold composition (12 hi/mr items of 100); judged means hi
  1.0000, mr 0.8333 are indicative only.
- **User impact:** mr 0.8333 is below the 0.85 combined gate on a 3-item
  slice; one mr worst-15 item (069) answered an Marathi question in
  English (content correct, judge scores content).
- **Follow-up owner:** Atharva.
- **Decision (delegated sign-off 2026-12-28):** **ACCEPT indicative slices**
  for the P5 gate (combined 0.9231/0.9385 is the gate metric; hi/mr means
  are recorded with sample sizes per T06 step 4 — `language_results.md`).
  Audit found no mr item in the sample (largest-remainder gave mr 0 slots)
  — recorded limitation; the mr language-consistency observation (English
  answer to Marathi question) is a P6+ product candidate. No gold expansion
  at P5 (frozen rev 3).

### 2.5 Audit-tooling refinement (034 false positive)

- **Cause:** `citation_metrics.audit_corpus` flags removed text reappearing
  in final output without checking re-verification in later attempts
  (gate_report.md §084-class exposure / 034 root-cause). Intentionally
  conservative.
- **Follow-up owner:** Atharva (eval-tooling change, not production).
- **Decision (delegated sign-off 2026-12-28):** **DEFER the refinement.**
  The conservative heuristic stays for P5: it produced zero true violations
  and the one flag (034) was root-caused as a false positive with the
  re-emitted sentence re-verified `supported` in its final attempt. The
  attempt-aware refinement (flag only removals not re-verified in the final
  attempt) is recorded as a post-P5 tooling task with its own tests — it is
  eval-tooling, not production, and changing it now would invalidate the
  committed audit trail without safety benefit.

## 3. D-P5-03 resolution record (APPROVED)

> **Status change:** D-P5-03 `open` → `resolved`.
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
> **Approval:** Atharva (owner) — **delegated to Claude Code, 2026-12-28**
> ("audit and sign off yourself all the pending things"). DECISION.md
> D-P5-03 updated to `resolved` in the same commit.

## 4. P5 gate dependency note — CLOSED

The former owner-executed blockers are resolved under the 2026-12-28
delegation: 20% audit executed and joined (11/13 agreements, 2 adjudicated),
025 strictness sign-off complete, disagreement adjudication complete
(`disagreement_review.md`), D-P5-03 approved (§3 above). P5-T06 and P5-T07
are marked `done` in TASKS.md. The delegation and its provenance limits
(pre-judgment selection fixed; post-judgment fill; AI-executed audit) are
disclosed in `answer_judging.md` and `disagreement_review.md` — P7 repeats
final evaluation independently and cannot rely on this waiver.
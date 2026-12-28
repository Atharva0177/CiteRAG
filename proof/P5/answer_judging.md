# P5-T06 — answer judging record

## Judge run (row 24)

- **Model:** `qwen/qwen4-35b-a3b` per **D-P5-07** — the P5-designated Ultra
  model is not provisioned for this account (deterministic account-level
  404); swap approved by owner 2026-12-26. The gate checklist's "Ultra judge"
  requirement is satisfied by this recorded swap.
- **Prompt/rubric:** `p5-t06-judge-v1` — versioned rubric, 0 / 0.5 / 1 scale,
  question-scope: an answer that fully and accurately addresses the asked
  question scores 1.0; unasked gold-scope extras weigh on 0.5 only when the
  judge applies them consistently (audit found application outliers — see
  `disagreement_review.md`).
- **Population:** 65 answered items from the row-23 bundled run
  (`proof/P5/bundled_run/corpus.jsonl` + `answers/`).
- **Result:** 65 ok / 0 parse_error / 0 transport_error; **mean 0.9231**
  ≥ 0.85 gate → PASS. First pass hit six HTTP 429s (items
  027/031/034/039/040/045); the incremental checkpoint + `--resume` retried
  exactly those six and merged — no judgment spent twice, none lost.

## Artifacts

- `proof/P5/judge/raw_judgments.jsonl` — 65 rows, strict JSON per item
  (score + rationale).
- `proof/P5/judge/judge_scores.jsonl` — 65 `{item_id, score}` rows.
- `proof/P5/judge/language_summary.json` — per-language means.
- `proof/P5/bundled_run/full_metrics_judged.json` — row-23 re-score with
  judge scores → eval_runs row **24** (config hash
  `85abc36119dd8947ec84ea74517824dc6422703e9e0865bdbf7d00f1d266e89c`;
  generation git SHA `30a67d3…` and corpus sha unchanged for comparability).
- `proof/P5/human_audit.csv` + `bundled_run/audit/` — 20% audit worksheet,
  selection metadata (fixed pre-judgment), join output.
- `proof/P5/disagreement_review.md` — both disagreements adjudicated;
  adjudicated overlay (combined 0.9385).
- `proof/P5/language_results.md` — per-language report with sample sizes.

## Replay without quota

`tests/test_judge_answers.py` replays the recorded judgments offline (no
NIM quota) — the T06 verify requirement. Judge tooling:
`packages/eval/judge_answers.py` (checkpoint + resume, strict-JSON parsing).

## Audit (20% sample)

- Selection: stratified by language, largest-remainder, seeded SHA-256
  ranking; seed `p5-t06-bundled-row23-20261226`; population hash recorded in
  `audit/audit_selection.json` — fixed **before** any judge result existed.
- Execution: **Claude Code under owner delegation (Atharva, 2026-12-28)**,
  disclosed in every row rationale and in `disagreement_review.md`.
- Outcome: 13 items scored; 11 agreements, 2 disagreements (001, 051 — both
  adjudicated to human 1.0 on question-scope grounds); 025 strictness
  sign-off complete; verifier false-support/false-removal categorization in
  `disagreement_review.md` (none evidenced).
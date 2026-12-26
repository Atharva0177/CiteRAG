# P5-T05 — verifier-off isolation proof

TASKS.md P5-T05: *"Run verifier off strictly in isolated evaluation; never
expose its unverified answers through production chat/UI or use it as a
runtime fallback."* This document is the production-config audit required by
the task's Verify line. Produced 2026-12-26 alongside
`packages/eval/ablate_all.py` (commit `4954e51`).

## 1. Production code path — verifier is unconditional

The answer pipeline's only verify call site is
`apps/api/services/regenerate.py:196` (`iter_pipeline_events` →
`verify_entailment(...)`), imported at line 49 from
`apps.api.verifier.entailment`. Every pipeline attempt (initial + the single
permitted strict regeneration) runs the verify stage; there is no branch,
flag, or config value that skips it. `chat_orchestrator` consumes
`iter_pipeline_events` and adds no toggle of its own.

Audit evidence (repo greps, 2026-12-26):

- `git grep -ln "ablate_all" -- apps/` → **no matches**: no production module
  imports the ablation driver.
- `git grep -n "verify_entailment" -- apps/` → single definition
  (`apps/api/verifier/entailment.py:367`) + single production call site
  (`regenerate.py:196`).
- `git grep -in "verifier" config/*.yaml` → no toggle key; the only hit is a
  models.yaml note about the verify role's request policy.

## 2. The off mode exists only in the eval driver

- `verifier_off_decision` (packages/eval/ablate_all.py) fabricates an
  `EntailmentDecision` with every claim `supported`, `gateway_calls: 0`, and a
  record labelled `{"verifier_off": true, "mode": "eval-only"}` — no
  artifact of an off-mode run can masquerade as a real verification.
- The swap happens exclusively through `verifier_off_patched()`, a context
  manager that replaces `apps.api.services.regenerate.verify_entailment`
  for the duration of one `with` block and restores the original on exit
  (including on failure). The production module is never edited; there is no
  persisted configuration, environment variable, or CLI flag in the
  production service that enables the mode.
- Test pin: `tests/test_ablate_all.py::test_verifier_off_patch_context_restores_production_verifier`
  asserts the original is restored;
  `test_verifier_off_stub_leaves_abstention_path_untouched` asserts the stub
  cannot suppress production refusals (an abstaining payload still refuses).

## 3. Output containment

Verifier-off answers are evaluation data only:

- The eval driver writes them under `proof/P5/ablation_runs/verifier_off/`
  with `verifier_off` in every trace label; they are **never** inserted into
  production conversation tables and never served through the chat API/UI.
- The production `eval_runs`/conversation schemas are untouched: the ablation
  writes its own row set (config hash + git SHA per run) for comparison only.

## 4. What the isolation does NOT claim

- The stub marks claims `supported` without any quote or entailment check —
  its outputs are unverified by construction. That is the point of the
  ablation (measure what the verifier earns), and the reason the mode is
  fenced to evaluation.
- No production fallback exists that could route a live request into the off
  mode: `apply_removal_policy` still fails closed on any real
  `EntailmentDecision` (D-F08), and the stub is only ever injected inside the
  driver's `with` block.

## Live-run artifacts (to be appended after the verifier-off eval run)

- `proof/P5/ablation_runs/verifier_off/` — traces, metrics, row labels.
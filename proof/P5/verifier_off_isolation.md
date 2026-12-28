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

## Live-run artifacts (completed 2026-12-26, commit `6e351e3`)

Run stats (from `verifier_off_manifest.json`):

- Gold: `final_v1` rev-3 (100 items); counts 69 answers / 31 refusals /
  0 failures; total wall 492.6 s.
- Provenance: `git_sha 8cdb60091128430650dbdb2eb1bf0008259fda80` (the
  `hosted_expected_reason` fix), config hash
  `85abc36119dd8947ec84ea74517824dc6422703e9e0865bdbf7d00f1d266e89c`
  (identical to the P5-T05 retrieval grid).
- Budget: gateway total 288 of cap 320 (`budget_exceeded: false`).
- Isolation held: `stub_label_audit: "pass"` — every verifier record in
  `corpus.jsonl` carries `{"verifier_off": true, "mode": "eval-only"}`
  (re-audited post-run over all 100 rows, zero violations); the stub was
  injected only via `verifier_off_patched()` inside the driver and restored
  on exit; production chat/UI never saw these answers.
- `removed_claims.jsonl` is empty (0 B): consistent with the stub marking
  every claim supported, so the removal policy had nothing to remove.
- Correctness is `not_judged` in `full_metrics.json` (0/69 judged) pending
  the phase-2 judge run; all other §4 metrics are LLM-free and final.

Artifacts committed under `proof/P5/ablation_runs/verifier_off/`:
`corpus.jsonl`, `answers/` (100 files, one per gold item),
`answer_corpus.md`, `refusals.md`, `draft_metrics.{json,md}`,
`full_metrics.json`, `removed_claims.jsonl`, `verifier_off_manifest.json`.
`corpus_partial.jsonl` was deleted by the driver on success.

Incident note: an earlier resume attempt failed 78/100 items with
`HostedCallError` before any network I/O. Root cause: the driver labels its
run `CITERAG_LIVE_CALL_REASON = "P5-T05 ablations on the frozen final_v1
gold set"`, but `default_chat_services` constructed `HttpxSender` with the
P0-T04 transport reason, and `assert_live_reason` rejected every hosted send
on mismatch. Fixed in `8cdb600` by adding the
`default_chat_services(settings, hosted_expected_reason=...)` keyword
(default `None` → P0-T04 reason, so production callers are byte-identical);
the driver now passes its own reason. The failed attempt consumed no
provider quota (the guard fires pre-HTTP). All 100 items completed cleanly
on the post-fix resume.
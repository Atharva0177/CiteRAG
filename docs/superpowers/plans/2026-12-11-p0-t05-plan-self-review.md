# P0-T05 Complete-Plan Self-Review

**Review date:** 2026-12-12
**Scope:** Planning Step 11 only; approved spec, SC-01–SC-48, locked interfaces, and planned Tasks 1–20.
**Implementation state:** No P0-T05 implementation, fixture generation, hosted call, commit, push, or PR was performed.

## 1. Spec coverage

The approved design's nine sections and all 48 coverage rows were checked against the detailed fragments. Every requirement has an implementation task and a verification gate. No requirement remains unmapped.

The review preserves these boundaries:

- P0-T04 evidence remains immutable and is independently reverified before and after any future live procedure.
- At most 31 serial hosted attempts are planned, with at least 1.6 seconds between send starts and no retries, fallbacks, or reruns.
- Real hosted dimensions, limits, rerank behavior, and multilingual quality remain unmeasured until separately authorized execution.
- Partial artifacts remain diagnostic and cannot close P0-T05.
- D-P0-03, D-P0-04, and D-P0-05 receive evidence only and remain open; P0-T08 retains final configuration choices.
- No production chunking, hybrid retrieval, migration, threshold calibration, P0-T06 work, or decision resolution is introduced.

## 2. Findings fixed inline

| Finding | Resolution |
| --- | --- |
| Coverage matrix used obsolete underscore call IDs. | Replaced with the locked hyphenated IDs used by fixtures, executor, artifacts, and verifier. |
| Proof-attribute examples used an obsolete response filename. | Normalized examples to `01-embed-batch-01.json`, including the Step 10 attribute check. |
| Multilingual ranking tests used `Passage` and `Query` without importing them. | Added both names to the Task 9 import instruction. |
| Hugging Face adapter required concrete `dict`, which can reject mapping-like `BatchEncoding`. | Changed the check to `Mapping`; fake processor now returns `UserDict` to exercise that boundary. Added the pinned repository constant to the locked interface map. |
| Task 12 imported orchestration names before their implementation, breaking its intermediate Ruff gate. | Split executor and orchestration imports between Tasks 12 and 13 according to first use. |
| Anticipated statuses could be supplied outside approved probe contexts. | Added pre-transport enforcement of slots `{4, 5, 6, 8, 11}` and a no-transport regression test. |
| Rerank-31 rejection test incorrectly omitted attempted slot 11. | Corrected the test to require slots `[10, 11, 12]`, slot-11 sequence 11, and quality continuation at slot 12. |
| Dependent calibration/orchestration failures returned incomplete outcomes without terminalizing the executor. | Added `ProbeExecutor.stop()` and invoked it on every incomplete `run_procedure` path; hosted-delta regression now proves later direct transport is denied. |
| Replay writer accepted `synthetic: false`. | Requires `synthetic` to be exactly `true` whenever the replay-only field is present; added rejection coverage. |
| Incomplete CLI outcome printing bypassed configured-secret redaction. | Wrapped the printed error with `redact(..., secrets=_secrets())`. |
| Independent verifier expected anticipated rejections to contain an error object, unlike executor artifacts. | Requires `error: null` and empty validation for anticipated rejections; failed results require an error object. |
| Independent verifier could not validate successful HTTP 200 over-limit contradictions and expected empty failure validation. | Added explicit slot-8 `contract_contradiction` handling, strict raw-response measurement/calibration, terminal-state checks, and a temporary-proof regression test. |
| Stale task references and file-ownership descriptions disagreed with final task numbering. | Corrected tokenizer loading to Task 17, fixture/live references to planning Steps 7/10, and probe-test ownership. |

## 3. Placeholder and type review

No unresolved implementation placeholder remains. Ellipses in `Protocol` methods and locked interface declarations are intentional type declarations; implementation steps provide concrete bodies. Test doubles and expected failures are explicit, not deferred work.

Cross-fragment names, dataclass fields, function signatures, artifact keys, report keys, fixture IDs, proof paths, and CLI markers were checked. Dependency direction remains:

```text
contracts/roles/transport -> capabilities -> probe executor/CLI
capabilities -> capability_evidence -> probe CLI
packages/eval/p0_multilingual -> probe executor and independent verifier
```

`capability_evidence.py` does not import the probe CLI. `proof/P0/verify_p0_t05.py` imports neither probe executors nor evidence writers. Reports and the independent verifier recompute from raw artifacts rather than trusting persisted validation or summary fields.

## 4. Procedure accounting review

- The locked ordered tuple contains 31 unique stable IDs.
- Slots 1–6 are batch sizes 1/2/4/8/16/32; slots 7–9 are token boundaries; slots 10–11 are rerank capacity; slots 12–19 are quality embeddings; slots 20–31 are quality reranks.
- Only rejected upper-batch rungs may skip later ladder slots. Slot 11 is always attempted after valid slot 10 and remains present when anticipated rejection occurs.
- Attempt sequence numbers are contiguous; budget slots strictly increase; optional skipped slots consume no sequence number.
- HTTP 400/413/422 are anticipated only in slots 4/5/6/8/11. HTTP 401/403/429 always stop.
- Successful slot-8 HTTP 200 is a failed `contract_contradiction`, preserves measurement metadata, and stops dependent work.
- Offline replay never sleeps. Live pacing uses monotonic send-start spacing of at least 1.6 seconds; timestamp verification allows only 0.001-second serialization tolerance.

## 5. Static verification evidence

A temporary ignored checker parsed every fragment and compiled every Python block. It also reconstructed the marked independent-verifier module and tests, ran Ruff F rules on those reconstructed files, checked task/step ordering, stable IDs, coverage rows, required fixes, and absence of commit/push commands.

Latest checker result before this record was written:

```text
PASS: Step 11 static structure; tasks=20; steps=129; python_blocks=76; verifier_lines=465; verifier_test_lines=315
PASS: verifier snippet Ruff F; 31 stable IDs; SC-01..SC-48; no obsolete IDs or commit/push commands
```

This is static plan verification, not implementation test execution. No planned pytest command, tokenizer download, replay, live CLI, or hosted verifier was run during Step 11 because P0-T05 implementation does not yet exist.

## 6. Remaining planning boundary

Step 11 ends with this review and fresh verification. Step 12 remains separate: assemble and save `docs/superpowers/plans/2026-12-11-p0-t05-embed-rerank.md`, then request final-plan approval. Implementation begins only after that approval, using inline `superpowers:executing-plans` and the approved task branch procedure.

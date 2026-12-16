# P0-T05 — Embedding/Rerank Contracts and Multilingual Quality Design

**Status:** Approved design, pending written-spec review
**Task:** P0-T05
**Requirements authority:** `PRD.md`; detailed execution status remains in `TASKS.md` and decision evidence in `DECISION.md`
**Design date:** 2026-12-06

## 1. Purpose and boundaries

Measure the hosted Nemotron 3.5 Embed 8B and Rerank 8B contracts, establish safe operating limits, and run a bounded English/Hindi/Marathi dense-to-rerank quality probe. Supply evidence for D-P0-03, D-P0-04, and D-P0-05 without prematurely resolving choices owned by P0-T08.

P0-T04 is complete at commit `119812e43ee0b33903e9d37d3dc28180cbdec957`. Its current and historical evidence is immutable. The original first real embedding response in `proof/P0/model_responses/embed.json` established a native dimension of 4096; `proof/P0/mistral_model_responses/embed.json` independently reproduced it. P0-T05 preserves both responses and checks every new response for consistency.

This task does not implement production chunking, hybrid retrieval, Qdrant/pgvector migrations, abstention calibration, or the P5 owner-document evaluation. It does not resolve D-P0-02 or start P0-T06. A quality weakness is evidence for the P0 gate, not permission to hide failures or invent a passing threshold.

## 2. Source-backed starting facts

Official NVIDIA API references and model pages were checked on 2026-12-06:

- Embed overview: <https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b>
- Embed API reference: <https://build.nvidia.com/nvidia/nemotron-3_5-embed-8b/apireference>
- Rerank overview: <https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b>
- Rerank API reference: <https://build.nvidia.com/nvidia/nemotron-3_5-rerank-8b/apireference>
- Embed model repository: <https://huggingface.co/nvidia/Nemotron-3.5-Embed-8B-BF16>
- pgvector index limits: <https://github.com/pgvector/pgvector#hnsw> and <https://github.com/pgvector/pgvector#ivfflat>

The embed overview describes a 32,768-token model context, while the hosted API reference states a 10,240-token input maximum. The endpoint API limit is the operative hypothesis to test; the overview value must not be copied into chunk configuration. The API documents `input_type=query|passage`, native 4096-dimensional output, and `truncate=NONE|END`. The existing gateway correctly omits `dimensions`, requests native float vectors, and uses `truncate=NONE`.

The rerank API documents the existing `/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking` route and a 10,240-token query-plus-passage pair limit. It does not state a candidate-count maximum or numeric logit range. The overview identifies raw relevance logits, with larger values indicating greater relevance. Candidate capacity and observed numeric range therefore require response evidence.

The public embed repository exposes tokenizer/processor assets at revision `bb53a521a740a113625b1d24794af5aefd2dfea7`, including `tokenizer.json`, `tokenizer_config.json`, `chat_template.jinja`, and `processor_config.json`. No weights are needed for text token counting.

Current pgvector documentation limits both HNSW and IVFFlat to 2,000 dimensions for `vector` and 4,000 for `halfvec`. An unchanged 4096-dimensional full-precision result therefore does not fit either index. P0-T05 records this compatibility evidence; P0-T08 makes the store choice.

## 3. Components

### `apps/api/nim_gateway/capabilities.py`

Provide batch request construction, strict response measurement, token-boundary input construction, and result summarization. Reuse `RequestSpec` and existing contract/transport boundaries. Extend existing response validators with expected-count support while preserving their default P0-T04 behavior; do not maintain divergent duplicate validators.

Embedding validation must:

- require the expected number of vectors;
- require unique integer indices covering every original input position;
- map vectors by original index rather than assuming response-array order;
- record whether response-array order matches input order;
- reject empty, non-finite, or inconsistent-dimension vectors;
- require 4096 dimensions in every live result.

Rerank validation must:

- support arbitrary expected candidate counts, including 6, 30, and 31;
- require unique original indices covering all inputs;
- require finite raw logits and non-increasing response order;
- preserve response order and original-index mapping;
- record ties without inventing a provider tie rule.

Local builders reject empty/whitespace text, empty batches, non-string entries, invalid input types, and invalid candidate counts before transport. Malformed live requests are not sent.

### `packages/eval/p0_multilingual.py`

Implement standard-library-only cosine similarity, deterministic dense ranking, top-six selection, per-query outcome construction, Recall@k, MRR, conditional rerank metrics, end-to-end metrics, and per-language summaries. Exact dense-score ties break by stable passage ID. No NumPy, SciPy, LLM judge, or network access is required.

### `apps/api/probe_model_capabilities.py`

Provide an offline-default fixture replay CLI and a separately gated live CLI. Use one serial procedure with stable probe IDs, contiguous attempted-sequence numbers, deterministic filenames, explicit dependency checks, sanitized artifact writes, and a pre-transport 31-call budget. Live mode requires the existing explicit environment opt-in, key, and exact P0-T05 reason. Transport expected-reason support must preserve the existing P0-T04 default.

No retry, fallback, or rerun path exists. Expected measurement rejections are distinguished from unexpected failures without repairing responses.

### Fixtures

Create `tests/fixtures/nim/embed_rerank/` with:

- deterministic request/response fixtures for batches, dimensions, index order, token boundaries, truncation, rerank capacity, ordering, and errors;
- tiny synthetic vectors used only for code verification;
- `corpus.jsonl`: 18 records with `passage_id`, `language`, and `text`;
- `queries.jsonl`: 12 records with `query_id`, `language`, `text`, and exactly one `gold_passage_id`;
- a manifest recording schema versions, counts, construction rules, and fixture hashes.

Fixture outcomes never appear as live quality evidence.

## 4. Tokenizer and safe chunk contract

Download only the public embed tokenizer/processor assets at the pinned revision, with remote code disabled. Record the revision, downloaded-file hashes, and runtime library versions. Routine tests use local doubles and never download assets.

Use the documented text chat template. For each short calibration input, compare raw-text token count, locally templated count, and hosted `usage`. Derive any constant hosted-template delta from the first one-input passage response, then verify that delta across subsequent batch responses. A missing tokenizer, failed template load, inconsistent delta, or count mismatch stops the procedure; no undocumented proxy is silently selected.

Construct boundary text from a verified repeatable token unit. Assert raw token length and locally templated length before sending so the calibrated hosted count is exactly 10,240 or 10,241. Do not use character length as a token proxy.

The application recommendation for P0-T08 is a final embedded-input maximum of 1,200 tokens, including the prepended section path. This retains the PRD table-splitting ceiling, is strictly below the tested hosted boundary, and avoids turning the provider maximum into a desired chunk size. P2 must enforce the final count after all prefixes are added.

## 5. Hosted measurement matrix

The procedure uses at most **31 serial hosted calls**. The table allocates maximum budget slots; stable probe IDs remain unchanged if the optional 31-candidate call is skipped.

| Budget slots | Probe | Calls |
| --- | --- | ---: |
| 1–6 | Embed passage batches of 1, 2, 4, 8, 16, 32 | 6 |
| 7 | Embed exactly 10,240 calibrated tokens with `truncate=NONE` | 1 |
| 8 | Embed 10,241 calibrated tokens with `truncate=NONE`; anticipated rejection | 1 |
| 9 | Embed 10,241 calibrated tokens with `truncate=END`; verify truncation | 1 |
| 10 | Rerank exactly 30 candidates | 1 |
| 11 | Rerank 31 candidates only after a valid 30-candidate response | 1 |
| 12–16 | Embed 18 quality passages in batches of 4, 4, 4, 4, 2 | 5 |
| 17–19 | Embed 12 quality queries in batches of 4, 4, 4 | 3 |
| 20–31 | Rerank six dense-selected candidates for each of 12 queries | 12 |

The one-input batch also supplies tokenizer calibration. All batch requests use unique short synthetic texts, native dimensions, `input_type=passage`, and `truncate=NONE`. The quality query batches use `input_type=query`.

For batches, record accepted/rejected status, usage, dimension consistency, index coverage, and ordering. The largest successful size is the observed safe operating batch. If a size receives an anticipated capacity rejection, stop the ladder. Continue later phases only if size four previously passed; otherwise quality batching cannot follow its frozen contract. A rejected upper rung brackets capacity but does not establish an exact untested hard maximum. Success at 32 means support for at least 32, not a maximum of 32.

The 30-candidate rerank call establishes direct PRD input compatibility and local top-eight selection. A valid 31-candidate response establishes headroom of at least 31; an anticipated rejection establishes an observed 30/31 boundary. Failure at 30 blocks compatibility and stops the procedure rather than silently reducing the product input count.

Aggregate minimum and maximum finite logits over every successful rerank response, including quality calls. Report them only as the observed range for this procedure. Do not infer probability calibration, a universal numeric scale, or an abstention threshold.

## 6. Multilingual quality method

### Dataset construction

Use 18 synthetic, non-confidential passages: six each in English, Hindi, and Marathi. Write 12 questions: four per language. Two passages per language remain unqueried distractors. Each question labels exactly one gold source.

Use structurally aligned construction, not duplicated translations of the same fact. Entities, values, and actions differ enough that no equivalent cross-language passage is an unlabeled valid answer. Include near-miss distractors that change an entity, value, or action. Freeze and hash the corpus and queries before live execution. The later live-authorization checkpoint includes fixture review; any unreviewed translation limitation remains explicit in the report.

### Fixed execution

1. Embed all passages using `input_type=passage` in the five frozen batches.
2. Embed all questions using `input_type=query` in the three frozen batches.
3. Compute cosine similarity against the complete mixed 18-passage corpus.
4. Rank descending, breaking exact ties by passage ID.
5. Select each query's dense top six without inspecting gold labels or injecting gold.
6. Rerank those six candidates once per query, including when gold is absent.
7. Map response indices back to passage IDs and preserve all ranks and logits.

### Per-query record

Write one JSONL record per question containing:

- query ID, language, text, and gold passage ID;
- dense gold rank, or null when absent;
- ordered dense top-six passage IDs and scores;
- gold-candidate presence;
- complete reranked passage IDs, original candidate indices, and raw logits;
- rerank gold rank, or null when absent;
- outcome `correct`, `incorrect`, or `gold_not_retrieved`.

### Per-language metrics

For each language, report `n=4` and:

- dense Recall@1, Recall@3, Recall@6, and MRR over the full mixed corpus;
- gold coverage in dense top-six candidates;
- conditional rerank top-one accuracy and MRR where gold is present;
- end-to-end dense-to-rerank Recall@1 and MRR, counting absent gold as a miss.

Do not replace per-language results with one aggregate. Do not claim cross-lingual retrieval, unanswerable-question behavior, hybrid retrieval, top-30-to-top-8 quality, threshold performance, statistical significance, or owner-document quality. This is a dense-only preliminary risk probe; P5 retains full evaluation.

## 7. Failure and safety policy

- Run serially with zero retries, fallback calls, and reruns.
- Stop all later calls on HTTP 401, 403, or 429.
- Treat HTTP 400, 413, or 422 as anticipated rejection only for the 10,241-token `NONE` request, an upper embed batch rung, or the 31-candidate request. Preserve exact status and sanitized body.
- A successful 10,241-token `NONE` response contradicts the measurement hypothesis and stops the procedure for review.
- A rejected 30-candidate request, failed required lower batch rung, unexpected status, transport failure, invalid JSON, schema mismatch, non-finite value, dimension mismatch, or tokenizer mismatch stops dependent work and leaves the task incomplete unless independently resolved with a newly authorized procedure.
- The 10,241-token `END` request must succeed within the documented limit and report truncation-consistent usage; production remains `NONE`.
- Disable redirects and environment-proxy trust. Persist only allowlisted response headers.
- Use synthetic inputs only and recursively redact configured secrets from success and failure artifacts.
- Never print or commit the API key. Routine checks remove it and disable live NIM use.

## 8. Evidence contract

Write new artifacts without modifying P0-T04 evidence:

- `proof/P0/embed_rerank_responses/*.json`: one sanitized artifact per attempted call with stable probe ID, attempt sequence, exact request, status, latency, allowlisted headers, raw response body or error, usage, and validation measurements;
- `proof/P0/model_limits.md`: sources, documentation conflicts, first-response link/hash, tokenizer evidence, dimensions, batch/token boundaries, rerank route/capacity/order/range, pgvector compatibility, and explicit limitations;
- `proof/P0/multilingual_probe.md`: frozen fixture hashes, method, per-language metrics, failures, and limitations;
- `proof/P0/multilingual_samples.jsonl`: all 12 per-query source/rank records;
- `proof/P0/t05_offline_check.log`, `t05_fixture_replay.log`, and `t05_live_verification.log`: captured verification output;
- `proof/P0/verify_p0_t05.py`: independent schema, request-order, hash, link, call-budget, and configured-secret verification.

Add scoped `.gitattributes` byte-preservation rules for new Markdown, JSONL, and response evidence before live generation. Preserve exact proof bytes across Windows/Linux checkouts. Offline replay artifacts remain labeled synthetic and use test temporary directories rather than overwriting live reports.

At closure, update P0-T05 checkboxes/status and D-P0-03/04/05 evidence only if all required evidence passes. Those decisions remain open for P0-T08 final configuration choices. Append dated decision history; no PRD requirement change is expected.

## 9. Test and delivery sequence

1. Obtain written-spec review, then produce and approve a detailed implementation plan.
2. Create branch `p0-t05-embed-rerank` from `119812e`; mark only P0-T05 `in_progress`.
3. Add focused failing tests for builders, validators, index mapping, token schedules, fixture replay, error stops, metrics, gold-free candidate selection, evidence redaction, and the 31-call ceiling.
4. Implement until focused tests pass, then run the complete offline gate in Conda `cv`.
5. Freeze and review multilingual fixtures and tokenizer metadata. Verify original P0-T04 hashes remain unchanged.
6. Present the exact 31-call procedure for separate live authorization. No live call is implied by design or plan approval.
7. After authorization, execute once, generate proof, independently verify it, and inspect every per-language outcome.
8. Run final Ruff, pytest, fixture replay, artifact/hash/link/secret checks, and original-evidence hash checks.
9. Summarize results and limitations honestly. Do not commit, push, close with incomplete evidence, or start P0-T06 without the required separate authorization.

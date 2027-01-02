# Chunk-granularity re-ingest — design

**Date:** 2027-01-02
**Status:** scope and pipeline approved (Section 1 of the design discussion); this
document is the full design, awaiting review before the implementation plan is written
**Branch:** `feat/p6-t07-use-case-gate`
**Scope:** full re-ingest of the 13-document `citerag_gold` corpus from source PDFs at
fact-level chunk granularity, followed by abstention recalibration rev-3 and a complete
PRD §4 re-proof on the new index.

---

## 1. Problem

Three consecutive chat-refusal incidents (2027-01-01) and one fresh battery (2027-01-02)
all trace to the same mechanism: **narrow facts buried inside large multi-page chunks
receive low rerank logits from the local NVFP4 reranker, and the abstention gate then
refuses a question the corpus can answer.**

Evidence from the 2027-01-02 battery on `01_employee_handbook.pdf` (document 1, seven
scenario-phrased questions). `chunk-0000` is a single 3156-character (~654-token) blob
that verifiably contains every fact below — carry-forward, expenses, restricted data,
lost laptop, meals, shifted schedule all confirmed present by substring match:

| Question | rank-1 chunk | rerank score | outcome |
|---|---|---|---|
| Pune default in-office days | `chunk-0000` | -2.3027 | answered ✓ |
| Leave balance 18 + 5 carry-forward | `table-part-12-0` | -2.6269 | refused |
| ₹12,000 expense claim after 10 days | `chunk-0000` | -2.6702 | refused |
| Restricted customer data, remote work | `chunk-0000` | -3.1676 | refused |
| Lost laptop, possible exposure | `chunk-0000` | -2.7543 | refused |
| ₹1,200/day domestic meals | `table-part-27-0` | -2.7230 | refused |
| Changed working schedule conditions | `chunk-0000` | -2.8319 | refused |

Six of seven are **false refusals**. Two observations matter:

1. **Dilution.** Score spread on one chunk is 0.87 logits. The threshold -2.471109
   slices through the middle of that spread, so outcome depends on phrasing rather than
   on whether the corpus holds the answer.
2. **Rank-1 misselection.** The meals question ranked a 25-token *contact* table
   (`table-part-27-0`) above the text chunk that holds the reimbursement rule. Wrong
   chunk ⇒ wrong score ⇒ refusal.

Prior incidents show the same pattern on other documents: the aquapure water-discard
question retrieved the correct chunk at rank 1 on every path yet scored -2.647348
(miss 0.176), while a differently-phrased question on the *same* chunk scored -2.3385.

### Ruled out

Score-scale drift was investigated first and **rejected**. The reranker is deterministic:
eleven gold items re-scored through the production path reproduce their frozen
calibration scores to four decimals (10/11 exact; `gold-final-v1-062` shifted +0.195 via
a rank-1 chunk change, not a scale change). Index contents, embed model identity
(`nemotron-3.5-embed-8b-local`), and vector dimension (4096) are unchanged across the
2027-01-02 reboot. The threshold is not miscalibrated for its own score scale — the
calibration set simply does not contain scenario-phrased questions, and the index
dilutes the facts they ask about.

### Why chunk granularity is the fix

- A fact-level chunk gives each narrow fact **its own dense vector**, so a
  scenario-phrased question can retrieve it directly instead of relying on a 654-token
  blob to survive the average.
- Shorter, focused passages are scored higher by the reranker, and tiny table fragments
  stop outranking the text chunk that actually answers the question.

This is a retrieval-quality fix at the source. It is **not** a threshold change: the
current threshold carries a calibrated harmful-flip margin under D-P5-01 and must not be
loosened ad-hoc.

---

## 2. Goals and non-goals

**Goals**

1. Re-ingest all 13 gold documents from source PDFs at fact-level granularity
   (`max_tokens = 250`), replacing the live `citerag_gold` index in place.
2. Re-embed and re-land the new chunks with zero hosted quota for embedding or rerank.
3. Recalibrate the abstention threshold (rev-3) on the new score scale under the same
   frozen selection rule as rev-2.
4. Re-prove all eight PRD §4 targets on the new index, including judge adjudication and
   the citation audit.
5. Verify the incident questions and the 2027-01-02 scenario battery end-to-end.

**Non-goals**

- No chunker surgery. `packages/chunking/block_chunker.py` is unchanged; the size change
  is a `ChunkingConfig` value.
- No change to the abstention gate mechanics, the rerank contract, or the retrieval
  pipeline.
- No repair of citations stored in pre-existing conversations (see §10).
- No change to the frozen gold set. `packages/eval/gold/final_v1.jsonl` stays byte-identical;
  historical `proof/` artifacts remain valid records of the *old* index only.
- No new Qdrant collection scheme, no index-version column, no dual-index state.

---

## 3. Approach selection

Three approaches were considered.

**A. In-place re-chunk with backup.** Reuse existing parsed blocks; re-chunk and
re-embed only. Minimal new code. *Rejected* — it does not re-verify the parse stage, and
the chosen scope (C) requires the whole pipeline from source.

**B. Parallel collection plus cutover.** Build `citerag_gold_chunks_v2` alongside the
live collection, verify, then swap. *Rejected* — the `chunks` table has no
index-version column, so dual state needs schema work plus collection plumbing through
config and repositories. The protection it buys is already provided more cheaply by the
backup in §5.

**C. Full re-ingest from source PDFs (chosen).** Re-render is skipped (renders reused),
but parse, chunk, embed and land all run again from the PDFs. This re-validates the
parse stage against the frozen model revision and produces a corpus whose provenance is
a clean source→index line, which is what a full §4 re-proof needs.

---

## 4. Architecture

One new driver script plus reuse of every existing component. No production code path
changes.

```
scripts/reingest_gold.py   (new; phases run separately, each idempotent)
   │
   ├─ phase backup    pg_dump gold tables + Qdrant snapshot
   ├─ phase reset     delete chunks/chunk_blocks/blocks, reset page parse state
   ├─ phase parse     WSL2 vLLM Nemotron-3.5-Parse, double pass  → blocks
   ├─ phase diff      compare re-parsed blocks against backup; report deltas
   ├─ phase chunk     plan_chunk_inputs(ChunkingConfig(max_tokens=250)) → upsert_chunks
   ├─ phase embed     LocalEmbedGateway batches ≤32 → set_chunk_embed_result
   ├─ phase land      recreate citerag_gold_chunks, upsert, reconcile, flip 'indexed'
   └─ phase verify    scenario battery + incident questions through the live path
```

Reused unchanged:

| Component | Role |
|---|---|
| `apps/worker/tasks/ingest.py::run_ingestion` | render/parse orchestration, resumable, D-F10 privacy gate |
| `apps/api/nim_gateway/local_embed.py::LocalEmbedGateway` | local embed 8001 |
| `apps/api/nim_gateway/local_rerank.py::LocalRerankGateway` | local rerank 8002 |
| `apps/worker/tasks/embed.py::plan_chunk_inputs` | blocks → chunk inputs (accepts custom `ChunkingConfig`) |
| `apps/api/repositories/chunks.py::upsert_chunks` | idempotent chunk + provenance write |
| `scripts/reembed_local.py` | embed-miss → cache → land phases |
| `scripts/land_gold_index.py` | Qdrant land + reconcile + status flip |
| `packages/eval/*` | full §4 metric chain |

---

## 5. Phase detail

### Phase 0 — prerequisites and resource coordination

Three hard constraints discovered during investigation:

- **Port 8000 collision.** The parse server binds `127.0.0.1:8000` inside WSL2
  (`Ubuntu-24.04`), and Windows localhost forwarding makes that collide with the chat
  API on `:8000`. The chat API must be **stopped** for the duration of the parse phase
  and restarted afterwards.
- **VRAM.** `config/parser.yaml` records a 11418 MiB peak on a 12 GB RTX 5070. The embed
  and rerank NVFP4 servers must be **stopped** while the parse model is resident; they
  start afterwards.
- **Source PDFs.** All 13 are present under `Test_RAG/` and match `documents.filename`.
  `Test_RAG/` is gitignored and its contents must never be committed.

Document `status` transitions through the existing states (`rendering` → `parsing` →
`embedding` → `indexed`); `land_gold_index.py` performs the final flip.

### Phase 1 — backup

- `pg_dump` of `citerag_gold`, tables `documents`, `pages`, `blocks`, `chunks`,
  `chunk_blocks`, `embed_cache` → `storage/backups/pre_chunk_rework_2027-01-02.sql`.
- Qdrant snapshot/backup of `citerag_gold_chunks` (56 points) →
  `storage/backups/qdrant_citerag_gold_chunks_2027-01-02/`.
- Record row counts and a sha256 of the dump. Refuse to proceed if the backup is
  missing or unreadable.

Rollback (§11) restores both.

### Phase 2 — reset

Delete in FK-safe order, restarting identity so ids are reissued from 1 exactly as they
are today (blocks 1-363, chunks 1-56):

```sql
TRUNCATE chunk_blocks, chunks, blocks RESTART IDENTITY;
UPDATE pages SET parse_status = 'pending', raw_output = NULL, parse_ms = NULL, error = NULL;
UPDATE documents SET status = 'parsing', error = NULL;
```

A single multi-table `TRUNCATE` is required rather than three `DELETE`s: it satisfies the
foreign keys in one statement (`chunk_blocks` → `chunks`/`blocks`, `blocks` → `pages`,
`chunks` → `chunks` on `continues_from`) and it is the only form that resets identity.
`pages` and `documents` are deliberately absent from the truncate list.

**Page rows and documents are kept, not recreated.** Page and document ids are the
stable identity that gold `expected_sources` (`document_id`, `page_no`) and every stored
conversation reference. `TRUNCATE … RESTART IDENTITY` on `blocks` is what keeps
`expected_sources[].block_ids` meaningful: re-parse inserts in the same order and
reissues the same ids.

`messages` are untouched — they have no FK to chunks, and citations are stored as jsonb.

### Phase 3 — re-parse

- Start the WSL2 parse server:
  `storage/parse-service/venv/bin/vllm serve /mnt/e/RAG/storage/models/Nemotron-3.5-Parse`
  on `127.0.0.1:8000`, using the existing stop script
  `storage/stop_p0_parse_service.py` for controlled shutdown.
- Model `nemotron-parse`, revision `ea2e1fe486bea3e7d0d505df9bafa4ad562407a0`, sampling
  `temperature 0 / top_k 1 / repetition_penalty 1.1 / max_tokens 8744` — all frozen in
  `config/parser.yaml` and `apps/parse_service/client.py`. Do not change any of them.
- Parse mode **double** (`merge_policy=alternatives`), concurrency 4, per the pinned
  production settings in `config/parser.yaml`. A reversal requires a new benchmark
  (D-P1-02); none is in scope.
- Drive `run_ingestion` per document with `PARSE_SERVICE_URL=http://127.0.0.1:8000/v1`.
  27 pages total. Renders are reused from `storage/renders/`; `run_ingestion` skips
  rendering when page rows already exist, which is the intended behaviour here.
- Zero hosted calls: parse is a local role. `plan_ingestion` (D-F10) still runs before
  any work.

### Phase 4 — parse-diff gate

Re-parse determinism is an assumption, and the design does not assume it. Before
chunking, compare the re-parsed blocks against the Phase 1 backup:

- per document: block count, and sha256 of normalised (whitespace-collapsed) block text
  in insertion order;
- report every document whose count or content hash differs.

**Gate:** if any document differs, **stop**. Chunking on shifted blocks would silently
invalidate gold `expected_sources[].block_ids` and the P6-T07 citation gate. A diff is
handled explicitly — either the parse regression is fixed, or block ids are remapped by
quote containment using the precedent in `scripts/run_p5_t05_single_parse.py` (whose
`remap` phase already solves this problem), and the remap is recorded as a proof
artifact. This decision is made with the user, not silently.

### Phase 5 — re-chunk

- `ChunkingConfig(max_tokens=250, overlap_ratio=0.12, counter=get_counter(assets_dir))`,
  passed explicitly to `plan_chunk_inputs(repo=…, document_id=…, config=…)`.
  `plan_chunk_inputs` reads `config/chunking.yaml` **only** for the tokenizer assets
  directory; `max_tokens` otherwise comes from the dataclass default (800), so the config
  value must be passed explicitly rather than edited into the yaml alone.
- `overlap_ratio` stays 0.12. Block-boundary-only packing is unchanged: the chunker
  never splits inside a block.
- Expected shape: blocks are ≤145 tokens (max observed 579 chars), so **zero oversized
  chunks** — the `oversized=True` path is not exercised. Roughly 3-5 chunks per document
  instead of 1-2, mostly single-page, which also improves citation granularity.
- Table parts (`table_max_tokens: 1200`) and charts are unaffected by the text size
  change.
- Persist with `upsert_chunks`, after `DELETE FROM chunk_blocks` and
  `DELETE FROM chunks WHERE document_id = %s` for that document: new chunk ids and counts
  differ from the old ones (a document goes from 1-2 chunks to 3-5), so an upsert alone
  would leave stale rows behind that the land phase would then reject as orphans.
  `upsert_chunks` resets `embed_status='pending'` and clears embed fields, and replaces
  `chunk_blocks` provenance per chunk, in one transaction.
- `config/chunking.yaml`: `limits.chunk_max_tokens` 800 → 250, with a revision note.
  The file is frozen (`frozen_at 2026-12-15`, P2-T04), so this is a recorded revision,
  not an edit in place — the `frozen_at` line and the D-F05 reference are updated to
  point at the new decision.

### Phase 6 — re-embed

- `LocalEmbedGateway` (vLLM 8001, `nemotron-3.5-embed-8b-local`, NVFP4, 4096-dim),
  batches ≤32 per `config/chunking.yaml::batch_max_inputs`.
- `embed_cache` is keyed on content hash, so every new chunk text is a miss and is
  embedded locally. **Zero hosted quota.**
- Reuse the phase structure of `scripts/reembed_local.py`: re-embed misses →
  `set_chunk_embed_result` → `put_cached_vector`. Rows already embedded in a previous
  partial run are skipped, so the phase is resumable.

### Phase 7 — re-land

- **Delete and recreate** the `citerag_gold_chunks` collection. This is required, not
  cosmetic: `land_gold_index.py::_reconcile` fails the run on `orphaned` points, and the
  56 old points reference chunk ids that no longer exist.
- Then run the land path: cached vector → `QdrantStore.upsert` with full FR-IDX-2
  payload, deterministic per-chunk point id
  `uuid5(…f"citerag:{collection_id}:{doc_id}:{chunk_id}")`, bounded reconcile retry,
  documents flipped to `indexed`.
- Reconcile must report zero `missing`, `orphaned`, and `mismatched` for every document.

### Phase 8 — strict gate-disabled gold run

Fresh, full gold run on the new index, with the abstention gate disabled so that every
item produces a real source outcome rather than a gate refusal. This is the input to
recalibration: a threshold can only be calibrated on outcomes that were actually
observed.

- Retrieval traces → `packages/eval/run_retrieval.py`.
- Answer generation → `packages/eval/run_answer_draft.py --live` over all 100 gold
  items. **~100 hosted NIM calls** (answer + verify + rewrite roles; embed and rerank
  stay local). This is the only quota spend in the project.
- Gate disabled for this run by leaving `abstention_threshold` unset for the run's
  config, per the existing `gate_disabled_uninitialized` path in
  `apps/api/services/abstention.py`. The committed `config/retrieval.yaml` threshold is
  not modified for this; the run uses an explicit run-local config, and the run records
  that the gate was disabled.

### Phase 9 — abstention recalibration rev-3

- Re-run the rev-2 selection rule from `packages/eval/recalibrate_abstention.py` on the
  new labeled scores: maximum all-split coverage subject to all-split refusal accuracy
  ≥ 0.90 (PRD §4) **and** harmful-flip margin ≥ 0.05.
- Fit/holdout split by `sha256(item_id)` parity, unchanged from `calibrate_abstention.py`.
- **Artifact naming:** `proof/P5/recal_v3/` is already taken by the P5-T04 *quote*
  recalibration (commit `30a67d3`, threshold 92 retained). New artifacts therefore live
  under `proof/P5/chunk_rework_2027-01-02/`, with
  `abstention_recalibration_selection_rev3.json` written beside the frozen rev-2 file
  rather than overwriting it. `abstention_recalibration_selection.json` (rev-2) stays
  byte-identical.
- Update `config/retrieval.yaml::abstention_threshold` and
  `abstention_threshold_version` to a new version string, with the provenance comment
  format used by rev-2 (incident, rule, metrics, evidence path).
- Update the pins in `tests/test_abstention.py` (`CALIBRATED_THRESHOLD`,
  `CALIBRATED_VERSION`, selection path) — TDD: the pin test goes red first, then green.
- **Additional validity check.** The calibration set is gold *factoid* phrasing and does
  not represent scenario-paraphrased questions. Rev-3 must additionally be evaluated
  against the 2027-01-02 scenario battery (§12). A threshold that passes gold but still
  refuses the battery is not acceptable, and that result is reported even if it means
  rev-3 selects a lower-coverage point.

### Phase 10 — full §4 re-proof

All eight targets re-proven on the new index, from the Phase 8 corpus:

| Target | Threshold | Driver |
|---|---|---|
| Recall@8 | ≥ 0.90 | `run_full.py` |
| MRR | ≥ 0.75 | `run_full.py` |
| Citation precision | ≥ 0.95 | `run_full.py` + citation audit |
| Citation recall | ≥ 0.98 | `run_full.py` + citation audit |
| Unsupported claim rate | ≤ 3% | `run_full.py` |
| Refusal accuracy | ≥ 0.90 | `run_full.py` (rev-3 threshold) |
| Answer correctness | ≥ 0.85 | `judge_answers.py --live` → `run_full.py --judge` |
| Query latency p95 | ≤ 30 s | `run_full.py` |

- Judge adjudication via `packages/eval/judge_answers.py --live` (hosted quota), then
  `run_full.py --judge` to fold scores into the metrics.
- Citation audit via `packages/eval/audit_highlights.py` /
  `packages/eval/run_p6_t07_gate.py` (the 20-citation gate) and the citation-precision
  population check.
- `packages/eval/target_report.py` for the eight-target report. It exits non-zero on any
  miss, and per repo convention a miss is documented, never silently accepted.
- One new `eval_runs` row via `run_full.py --dsn` / `run_retrieval.py --dsn`, with
  mandatory provenance: config hash, git SHA, model and prompt identities. Baseline row 24
  is left untouched as the historical record.

### Phase 11 — incident and battery verification

Through the **live** path (chat API, threshold rev-3), each verified and recorded:

- water discard — *"how many litres of water should be discarded in first use"*
  (incident 4, was -2.647348 vs -2.471109);
- meal break — *"how long is the meal break"* (incident 3, was -2.456682);
- working hours (incidents 1-2);
- all seven 2027-01-02 scenario questions, with the pre-fix scores in §1 as the
  before/after comparison.

If a question is still refused after re-chunk and rev-3, that is reported as evidence
that the quantized reranker is the deeper cause, and the reranker (not the threshold and
not the chunk size) becomes the next subject. No further silent tuning.

### Phase 12 — documentation

- `DECISION.md`: **append** a revision to D-F05 (chunk size 400-800 → fact-level 250,
  with the dilution evidence) and a new revision for the abstention threshold (rev-3).
  History is never edited.
- `TASKS.md`: gate entries for the re-ingest and re-proof.
- `proof/P5/chunk_rework_2027-01-02/`: parse-diff report, chunk statistics
  (before/after per document), recalibration selection JSON + curve, §4 target report,
  battery results, manifest with config hash and git SHA.
- `.remember/` session entry.

---

## 6. Error handling

| Failure | Behaviour |
|---|---|
| Backup missing/unreadable | refuse to start Phase 2 |
| Parse page fails after retries | existing `run_ingestion` behaviour: page marked `failed`, document not failed (D-F04); job is resumable |
| Parse service outage | `ParseServiceOutage` → job pauses, stays resumable; never fails the document |
| Parse-diff gate trips (§5 Phase 4) | stop before chunking; escalate to user with the diff |
| Chunk id collision on upsert | `upsert_chunks` raises on duplicate `chunk_id` within a document — fail loudly |
| Embed batch failure | phase is resumable; already-embedded chunks skipped on re-run |
| Qdrant reconcile mismatch | bounded retry (6 × 6 s), then `SystemExit` — never lands a partial index |
| Hosted call attempted where local was intended | probe/driver gateways refuse non-local roles; eval drivers use a fail-loud hosted stub |
| §4 target miss | `target_report.py` exits non-zero; miss documented, not accepted silently |

---

## 7. Testing

TDD, red before green, per repo convention:

1. **Chunk-size config test** — `plan_chunk_inputs` with `max_tokens=250` produces chunks
   whose `token_count ≤ 250` (except an oversized single block, which the current corpus
   cannot produce), and no chunk spans more blocks than before. Fails first against the
   default 800.
2. **No-oversized assertion** — for all 13 documents, zero chunks with `oversized=True`.
3. **Config-agreement test** — `config/chunking.yaml::limits.chunk_max_tokens` equals the
   `ChunkingConfig` value the driver passes (the repo already tests config agreement
   rather than assuming it).
4. **Abstention pin test** — `tests/test_abstention.py` updated to the rev-3 value and
   selection path; red first, then green; the replay test still asserts all-split refusal
   accuracy ≥ 0.90.
5. **Reset-order test** — the reset SQL leaves `documents`/`pages` counts unchanged and
   reissues `blocks`/`chunks` ids from 1.
6. **Reconcile test** — after land, zero missing/orphaned/mismatched for every document.

Full offline suite must stay green (`pytest`), and the PG-gated suite runs against
`citerag_pg_test` — never against `citerag_gold`.

---

## 8. Acceptance criteria

The project is done when all of the following hold:

1. 13 documents re-ingested from source PDFs; block counts and content hashes match the
   pre-rework parse, or any diff is explicitly resolved and recorded.
2. Zero chunks above 250 tokens; zero oversized chunks; every document has ≥1 chunk.
3. All chunks embedded locally (4096-dim), zero hosted embed/rerank calls.
4. Qdrant reconcile clean for all 13 documents; all documents `status='indexed'`.
5. Abstention threshold rev-3 selected under the rev-2 rule, with all-split refusal
   accuracy ≥ 0.90 and harmful-flip margin ≥ 0.05, plus the scenario-battery check
   reported.
6. All eight §4 targets re-proven on the new index, with judge scores and the citation
   audit; any miss documented.
7. New `eval_runs` row committed with full provenance.
8. The three incident questions and all seven scenario questions answered through the
   live path.
9. `DECISION.md` revisions appended (D-F05, threshold rev-3); `config/retrieval.yaml`
   and `config/chunking.yaml` updated with provenance; `Test_RAG/` never committed.
10. Offline test suite green; no secrets in any artifact.

---

## 9. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Re-parse is not bit-identical | gold `block_ids` go stale; citation gate breaks | Phase 4 diff gate stops before chunking; quote-containment remap precedent exists |
| Smaller chunks lower Recall@8 or MRR | §4 targets regress | full re-proof measures it; backup allows rollback; results reported either way |
| Citation precision drops (more chunks, more citations) | §4 target regression | citation audit in Phase 10; documented, not hidden |
| Rev-3 threshold still refuses scenario questions | user-visible refusals persist | battery is an explicit acceptance criterion (§8.5); if it fails, the reranker is the next subject |
| VRAM/port contention | parse or embed server fails to start | Phase 0 sequencing: stop chat API and both NVFP4 servers before parse |
| Quota overrun in Phase 8 | ~100 NIM calls, plus judge | single documented spend; fail-loud hosted stub in any local-intended path |
| Old conversations reference dead chunk ids | stale citations in history | accepted side effect (§10); no migration attempted |

---

## 10. Known side effects (accepted)

- **Stale citations in old conversations.** `messages` keep jsonb citations pointing at
  chunk ids from the old index. After re-chunk those ids either name a different chunk or
  do not exist. No migration is attempted; the chat path already grounds candidates
  against PostgreSQL and drops ungrounded ones, so live behaviour degrades to "no
  citation" rather than "wrong citation".
- **Frozen proof artifacts describe the old index.** Every `proof/` artifact produced
  before this project (including the rev-2 abstention selection and baseline eval row 24)
  remains byte-identical and is valid only for the pre-rework index. New artifacts live
  under `proof/P5/chunk_rework_2027-01-02/`.
- **`config/chunking.yaml` frozen marker revised.** The P2-T04 freeze is recorded as
  revised with the new decision reference, not silently overwritten.

---

## 11. Rollback

Single transaction of restore steps, in order:

1. Stop the chat API.
2. `pg_restore` the Phase 1 dump into `citerag_gold` (drops and recreates the six tables).
3. Restore the Qdrant `citerag_gold_chunks` snapshot; verify 56 points and reconcile.
4. Restart embed 8001, rerank 8002, then the chat API.
5. Verify one known question answers, and that `config/retrieval.yaml` shows the rev-2
   threshold if the config change is also reverted.

Reverting the code side is `git revert` of the driver/config commits; no production code
path was changed, so rollback touches data and config only.

---

## 12. Scenario battery (fixture)

The seven 2027-01-02 questions are preserved as a fixture under
`proof/P5/chunk_rework_2027-01-02/scenario_battery.jsonl` with their pre-fix scores, so
the before/after comparison in Phase 11 (§5) is reproducible rather than remembered.
They are a *validation* set, not part of the frozen gold set, and are never merged into
`final_v1.jsonl`.

| # | Question (abridged) | pre-fix rank-1 | pre-fix score |
|---|---|---|---|
| 1 | Remote 3 days/week from Pune — default in-office days? | chunk-0000 | -2.3027 (answered) |
| 2 | 18 annual leave + 5 carried forward — max balance? | table-part-12-0 | -2.6269 |
| 3 | ₹12,000 expense claim after 10 calendar days | chunk-0000 | -2.6702 |
| 4 | ₹1,200/day domestic meals — eligible per day? | table-part-27-0 | -2.7230 |
| 5 | Restricted customer data — remote equipment rules? | chunk-0000 | -3.1676 |
| 6 | Lost laptop, possible exposure — what to do/avoid? | chunk-0000 | -2.7543 |
| 7 | Shifted schedule from 9:30-6:00 — conditions? | chunk-0000 | -2.8319 |
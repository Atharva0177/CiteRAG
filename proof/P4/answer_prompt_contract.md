# P4-T01 — Grounded answer prompt and schema contract

**Date:** 2026-12-18 · **Branch:** `p4-t01-answer-prompt` · **Hosted calls: 0** (module never calls a gateway; network blocked in tests by conftest)

## Scope

TASKS.md P4-T01 (PRD §6, §7.5 FR-GEN-1/3, §10; D-F03, D-F07). Versioned answer
prompt + exact answer JSON schema, enforced by a pure offline validator and a
request builder traced to the frozen `roles.answer` settings.

## Versioned prompts (`config/prompts/`)

| File | `# version:` | Role |
|---|---|---|
| `answer_v1.txt` | `p4-t01-answer-v1` | Grounded answer: only labeled C1–C8 context; abstain on insufficiency; every factual sentence a `claim` with ≥1 chunk ID and a verbatim quote ≤25 words; `connective` sentences carry no facts/IDs/quote; exact JSON shape; summary composed only from the answer's factual claims. |
| `answer_strict_v1.txt` | `p4-t01-answer-strict-v1` | Strict regeneration variant for FR-VER-4 (>30% claims removed): no connectives, every sentence quote-backed, abstain over guessing. Consumed by P4-T05. |

Version header is mandatory (`load_answer_prompt` raises without it); `#`
comment lines never enter the body — same convention as `rewrite.txt`.

## Settings trace (D-F03)

`config/models.yaml roles.answer` (frozen, P0-T08): model
`nvidia/nemotron-3.5-super-vl-120b-a12b`, `temperature: 0`, `max_tokens: 512`,
`reasoning_effort: none` (reasoning off), fallback
`llama-3.3-nemotron-super-49b-v1.5` recorded. `load_answer_settings()` exposes
all of it plus `reasoning_off`; `answer_config_identity()` emits the full
traceable identity. Any model/prompt change requires an eval run with config
hash/git SHA — new prompt files under `config/` are automatically covered by
`config_hash()` (packages/eval/run_retrieval.py), so identity stays auditable.

## Request body (`build_answer_body`)

`model`, `messages` (system = prompt body, user = question + rendered labeled
context), frozen `temperature`/`max_tokens`/`reasoning_effort`, `stream: false`,
and `response_format: json_schema` reusing the P0-proven `ANSWER_SCHEMA`
(`apps/api/nim_gateway/roles.py`; Super VL accepted this control in P0-T04 —
`apps/api/nim_gateway/evidence.py`). Labeled chunks render `C1: ...`;
neighbor chunks render `[neighbor, not citable]` so they can never be cited.

## Schema rules (`apps/api/schemas/answer.py`)

Exact shape (PRD §10 / D-F07): top-level keys exactly
`{abstain, abstain_reason, summary, paragraphs}`; sentence keys exactly
`{text, type, chunk_ids, quote}`. Rejected:

- claim without ≥1 chunk ID or without a quote (missing evidence);
- connective carrying chunk IDs, a quote, or a chunk-ID label inside its text (factual connective; TASKS step 2 "no facts, IDs, or quote");
- quote > 25 words (FR-GEN-3); exactly 25 passes;
- unknown sentence types;
- malformed paragraphs (non-list paragraph, empty paragraph, non-dict/empty-text sentence, extra/missing keys);
- unsupported abstention combinations (abstain without reason, reason on a non-abstained answer, abstained answer with summary prose or paragraphs);
- chunk IDs that are not C-labels (database IDs never appear in answers).

All violations are collected into one `AnswerSchemaError` message so P4-T02
repair can classify them. Quote-vs-chunk text matching and context membership
are P4-T03 (FR-VER-1/2); this layer checks shape and evidence presence only.
`parse_answer_output` treats model output as inert data — never executed.

**Residual risk (documented, not fixable offline):** a connective whose
*prose* states a fact without any ID/quote marker cannot be detected by shape
checks — the prompt forbids it and the C-label-in-text rule catches the most
likely leak, but full semantic detection of connective factuality would
require entailment over connectives, which the D-F07 verifier contract (one
result per claim) does not cover. Recorded here so P4-T04/T05 do not assume
connectives are machine-audited.

## Tests

`tests/test_answer_schema.py` — 20 tests, all offline (see
`answer_schema_tests.log`). Covers every TASKS.md Verify bullet plus prompt
versioning, settings trace, body shape, strict variant, and parse behavior.
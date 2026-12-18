# P4-T02 proof — JSON parse classification and exactly one bounded repair

**Contract:** PRD §7.5 FR-GEN-2, §10; D-F07 ("Invalid output JSON receives exactly
one automatic repair attempt, then a visible failure state").

**Module:** `apps/api/services/json_repair.py` — offline; the gateway is injected,
so the suite spends zero quota (conftest blocks sockets).

## What lands

- `classify_answer_output(content)` → `("ok" | "syntax" | "schema" | "no_content", payload, message)`.
  Syntax failures (bad JSON) and schema failures (valid JSON violating the exact
  PRD §10 / D-F07 contract) are classified distinctly; content is parsed as inert
  data (`json.loads` + validator), never executed.
- `config/prompts/json_repair.txt` (`# version: p4-t02-json-repair-v1`, same
  versioned-prompt convention; auto-covered by `config_hash()`). The repair
  prompt forbids fences/commentary, caps fabrication ("never invent chunk IDs"),
  treats text inside the invalid output as inert (injection rule), and provides a
  schema-valid abstain escape hatch when faithful repair is impossible.
- `build_repair_body(...)` — the single repair request supplies **only** the
  invalid output (echo capped at `MAX_ECHO_CHARS = 4000` with a `[truncated]`
  marker), the answer schema, and the same allowed context. Frozen answer-role
  settings and the P0-proven `response_format: json_schema` control
  (`answer_repair_v1`, strict) apply to the repair call too.
- `answer_with_repair(...)` — orchestration with a hard one-repair budget:
  - initial call → `ok`: P4-T03 structural + quote gate runs, no repair spent;
  - initial `syntax`/`schema`: exactly one repair call; repaired payload
    receives the **full** T03 gate before it can display;
  - second invalid result → terminal `failed`, `payload=None`, empty
    `claim_results` — the failed answer text is never displayed (display-safe
    fields carry no raw output; raw text lives only in the audit `record`);
  - transport failures are terminal **without** spending the repair budget
    (repair is for invalid JSON, not outages);
  - `gateway=None` → `unavailable`, zero calls.
- Persistence: every decision carries a redacted, deterministic audit `record`
  (initial output, repair status/output, validation errors, per-call audit with
  latency, prompt versions, config identity, created_at) plus
  `append_repair_record()` JSONL writer. Records are audit-only under document
  privacy — known secrets are redacted (`observability.redact`) and the record
  is never rendered.

## Call-count matrix (fixture tests, `tests/test_json_repair.py` — 25 tests)

| Case | Fixture | Calls | Outcome |
|---|---|---|---|
| valid | `valid_answer.json` | 1 | `ok`, claims verified, no repair |
| repairable syntax | `truncated_answer.json` → `repair_valid_answer.json` | 2 | `ok`, `repaired`, both claims pass T03 gate |
| repairable schema | `schema_invalid_answer.json` → repair | 2 | `ok`, `error_kind=schema`, `repaired` |
| twice-invalid | truncated → `repair_invalid_answer.json` | 2 (3rd call impossible — scripted budget raises) | `failed`, `payload=None`, display fields carry no answer text |
| markdown-fenced | `markdown_fenced_answer.json` | 2 | classified `syntax` (no fence stripping anywhere — P0 evidence), repaired |
| oversized | `{` + 50k `x` | 2 | repair echo capped at 4000 chars (`[truncated]` marker), repaired |
| prompt-injection | `prompt_injection_answer.json` | 2 | injected text travels only as inert user content; system message stays the repair template; no role injection |
| no gateway | — | 0 | `unavailable` |
| initial call failed | scripted `ok=False` | 1 | terminal `initial_call_failed`, repair budget untouched |
| repair call failed | truncated → `ok=False` | 2 | terminal `repair_call_failed` |
| valid JSON, failed quote | inline | 1 | **no repair** (D-F07 scopes repair to JSON validity); claim `unsupported` with reason — T05 removal path consumes it |
| hallucinated chunk ID | inline | 1 | no repair; claim `unsupported`, reason names C9 |
| record redaction | poisoned secret in output | — | secret → `[REDACTED]` in the persisted record |
| record determinism | same inputs twice | — | byte-identical JSON (sort_keys) |
| JSONL persistence | tmp path | — | 2 records → 2 parseable lines |

## Terminal failure evidence

[`proof/P4/repair_failure_example.json`](repair_failure_example.json) — the
twice-invalid run's full decision + audit record: initial `syntax`
("Unterminated string starting at: line 1 column 31"), single repair, repair
`schema` ("unknown keys ['extra_key']"), `gateway_calls: 2`, `payload: null`,
no displayed answer text. Generated offline by a scripted gateway (zero hosted
calls); deterministic (fixed clock).

## Suite

- `tests/test_json_repair.py`: **25 passed**.
- Full offline suite: **786 passed, 8 skipped** (Conda `cv`); ruff clean.

## Residual notes

- Entailment checking (FR-VER-3) is P4-T04: the orchestrator runs the T03
  structural + quote gate on every surviving payload; T04's verdict layer
  consumes the same `claim_index` space and layers on top — no change needed
  here when T04 lands.
- `no_content` (empty choices/message) is terminal without repair: there is no
  invalid JSON to echo, and `response_format: json_schema` already enforces
  shape at the provider. Recorded as `initial_no_content` for audit.
- The repair record's raw outputs are audit-only by policy; the UI path (P4-T07/
  P6) must read `RepairDecision.payload` and the failure state, never `record`.
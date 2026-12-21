"""P4-T02: strict answer-JSON parse classification + exactly one bounded repair.

FR-GEN-2 / D-F07: invalid answer JSON receives **exactly one** automatic
repair attempt, then a visible failure state that never displays the failed
answer text. This module:

- classifies one model output as ``ok`` / ``syntax`` / ``schema`` /
  ``no_content`` without executing any model-provided content (the payload is
  ``json.loads``-ed and validated as inert data — P4-T01 contract);
- builds a bounded repair request that supplies only the invalid output
  (echo-capped), the answer schema, and the same allowed context, using the
  versioned repair prompt ``config/prompts/json_repair.txt``;
- orchestrates initial call → (one repair) → full structural + quote gate
  (P4-T03) on whatever payload survives, so a repaired answer receives every
  check before it can be displayed;
- emits a redacted, deterministic persistence record (initial output, repair
  status/output, validation errors, per-call audit, timings) for audit — never
  for display.

Transport failures are terminal (repair is for invalid JSON, not outages), so
a failed hosted call never spends the repair budget. Nothing here calls a
gateway directly; the gateway is injected, so the offline test suite spends no
quota. Entailment (P4-T04) and removal/regeneration (P4-T05) layer on top of
the claim statuses produced here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.api.nim_gateway.roles import ANSWER_SCHEMA
from apps.api.observability import redact
from apps.api.schemas.answer import (
    MAX_QUOTE_WORDS,
    AnswerPayload,
    AnswerSchemaError,
    validate_answer_payload,
)
from apps.api.services.answer import (
    answer_config_identity,
    build_answer_body,
    format_labeled_context,
    load_answer_prompt,
    load_answer_settings,
)
from apps.api.verifier.structural import ClaimVerification, verify_answer_claims

__all__ = [
    "MAX_ECHO_CHARS",
    "RepairDecision",
    "classify_answer_output",
    "load_repair_prompt",
    "build_repair_body",
    "answer_with_repair",
    "append_repair_record",
    "shorten_overlength_quotes",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REPAIR_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "json_repair.txt"
DEFAULT_ANSWER_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "answer_v1.txt"
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# Bound on the invalid output echoed into the repair request so a hostile or
# oversized first answer cannot flood the repair prompt (D-F07: one bounded
# attempt). The echo is capped; the schema and allowed context are not.
MAX_ECHO_CHARS = 4000
_TRUNCATION_MARKER = "...[truncated]"
_WORD_RE = re.compile(r"\S+")


@dataclass(frozen=True)
class RepairDecision:
    """Outcome of one answer generation, with at most one repair attempt.

    Display-safe fields (``status``, ``payload``, ``error_*``, ``claim_results``)
    never carry the raw failed answer; the raw outputs live only in ``record``
    (audit, redacted, never rendered). On a terminal failure ``payload`` is
    ``None`` and ``claim_results`` is empty, so nothing unverified can display.
    """

    status: str  # "ok" | "failed" | "unavailable"
    payload: AnswerPayload | None
    repair_attempted: bool
    repair_status: str
    error_kind: str | None
    error_message: str | None
    repair_error_kind: str | None
    repair_error_message: str | None
    claim_results: tuple[ClaimVerification, ...]
    gateway_calls: int
    prompt_version: str
    repair_prompt_version: str
    record: dict[str, Any] = field(default_factory=dict)


def classify_answer_output(content: str | None) -> tuple[str, AnswerPayload | None, str | None]:
    """Classify one model output as ``ok`` / ``syntax`` / ``schema`` / ``no_content``.

    Returns ``(kind, payload, message)``. Model-provided content is inert: it is
    parsed with :func:`json.loads` and validated, never executed. A syntax
    failure (bad JSON) is distinct from a schema failure (valid JSON that
    violates the PRD §10 / D-F07 contract), so P4-T02 can report both.
    """
    if content is None:
        return "no_content", None, "model output carried no content string"
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        return "syntax", None, f"invalid JSON in answer output: {exc}"
    try:
        return "ok", validate_answer_payload(parsed), None
    except AnswerSchemaError as exc:
        return "schema", None, str(exc)


def load_repair_prompt(path: Path | str = DEFAULT_REPAIR_PROMPT_PATH):
    """Load the versioned repair prompt (same ``# version:`` convention)."""
    return load_answer_prompt(path)


def _echo_capped(invalid_output: str) -> str:
    if len(invalid_output) > MAX_ECHO_CHARS:
        return invalid_output[:MAX_ECHO_CHARS] + _TRUNCATION_MARKER
    return invalid_output


def build_repair_body(
    invalid_output: str,
    *,
    repair_prompt,
    settings,
    context: Sequence[Any] | None = None,
    kind: str = "syntax",
    message: str | None = None,
) -> dict[str, Any]:
    """Bounded repair request: invalid output (capped) + schema + allowed context.

    Uses the frozen answer settings and the P0-proven ``response_format``
    json_schema control (``answer_repair_v1``), so the repair call is held to
    the same schema enforcement as the original answer call.

    ``kind`` selects the instruction variant (D-P4-03): ``syntax`` keeps the
    original fix-only-syntax contract; ``schema`` adds the one permitted
    reword — shortening an over-length claim quote to its verbatim prefix —
    plus the concrete validation errors in ``message`` so the repair model
    knows exactly which contract violations to fix.
    """
    echoed = _echo_capped(invalid_output)
    schema_json = json.dumps(ANSWER_SCHEMA, indent=2, ensure_ascii=False)
    context_block = (
        format_labeled_context(context) if context else "(no context supplied)"
    )
    if kind == "schema":
        instruction = (
            "The previous answer output violated the answer JSON schema. "
            "Reproduce it as a single schema-valid JSON object. Fix only the "
            "schema violations. The one permitted reword (D-P4-03): a claim "
            "quote longer than 25 words may be shortened to its leading words "
            "— the shortened quote must remain a verbatim prefix of the "
            "original quote. Do not add, remove, or reword any other factual "
            "content, and do not invent chunk IDs."
        )
        if message:
            instruction += f"\n\nContract validation errors:\n{message}"
    else:
        instruction = (
            "The previous answer output was invalid JSON. Reproduce it as a "
            "single valid JSON object matching the schema exactly. Fix only "
            "the JSON syntax; do not add, remove, or reword factual content, "
            "and do not invent chunk IDs."
        )
    user_content = (
        f"{instruction}\n\n"
        f"Schema:\n{schema_json}\n\n"
        f"Invalid output:\n{echoed}\n\n"
        f"Allowed context (for restoring verbatim quotes and chunk IDs):\n{context_block}"
    )
    return {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": repair_prompt.template},
            {"role": "user", "content": user_content},
        ],
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "reasoning_effort": settings.reasoning_effort,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer_repair_v1", "strict": True, "schema": ANSWER_SCHEMA},
        },
    }


def shorten_overlength_quotes(content: str | None) -> str | None:
    """Apply D-P4-03's one permitted reword deterministically, in code.

    Every claim quote longer than ``MAX_QUOTE_WORDS`` is truncated to its
    verbatim prefix — a byte-exact slice through the end of the 25th word, so
    internal whitespace, punctuation, and the quote's substring relationship
    to the source chunk all survive. Returns the re-serialized JSON, or
    ``None`` when the content does not parse, is not a JSON object, or
    carries no over-length claim quote. Nothing here invents, rewords, or
    reorders content: the model's own words, verbatim, cut at a word
    boundary. The 2026-12-21 corpus re-run showed the repair model sometimes
    ignores the shortening permission outright, which is why this path exists.
    """
    if content is None:
        return None
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    paragraphs = parsed.get("paragraphs")
    if not isinstance(paragraphs, list):
        return None
    changed = False
    for paragraph in paragraphs:
        if not isinstance(paragraph, list):
            continue
        for sentence in paragraph:
            if not isinstance(sentence, dict) or sentence.get("type") != "claim":
                continue
            quote = sentence.get("quote")
            if not isinstance(quote, str):
                continue
            words = list(_WORD_RE.finditer(quote))
            if len(words) > MAX_QUOTE_WORDS:
                sentence["quote"] = quote[: words[MAX_QUOTE_WORDS - 1].end()]
                changed = True
    if not changed:
        return None
    return json.dumps(parsed, ensure_ascii=False)


def _extract_content(result_body: Any) -> str | None:
    """Pull assistant text out of an OpenAI-shaped chat body, or None."""
    if not isinstance(result_body, dict):
        return None
    choices = result_body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    choice = choices[0]
    if not isinstance(choice, dict):
        return None
    message = choice.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    return content if isinstance(content, str) else None


def _chunks_by_label(context: Sequence[Any]) -> tuple[list[str], dict[str, str]]:
    labels: list[str] = []
    by_label: dict[str, str] = {}
    for chunk in context:
        if isinstance(chunk, tuple):
            label, text = chunk[0], chunk[1]
        else:
            label, text = getattr(chunk, "label", None), getattr(chunk, "text", "")
        if label:
            labels.append(str(label))
            by_label[str(label)] = str(text)
    return labels, by_label


def _call_audit(phase: str, result) -> dict[str, Any]:
    return {
        "phase": phase,
        "ok": bool(getattr(result, "ok", False)),
        "status_code": getattr(result, "status_code", None),
        "latency_ms": getattr(result, "latency_ms", None),
        "error": getattr(result, "error", None),
        # P4-T08 item 083: truncation must be diagnosable from the record.
        "finish_reason": _finish_reason(result),
        "output_chars": _output_chars(result),
    }


def _finish_reason(result) -> str | None:
    body = getattr(result, "body", None)
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    choice = choices[0]
    if not isinstance(choice, dict):
        return None
    reason = choice.get("finish_reason")
    return reason if isinstance(reason, str) else None


def _output_chars(result) -> int | None:
    content = _extract_content(getattr(result, "body", None))
    return len(content) if content is not None else None


def _error_kind(result) -> str:
    err = getattr(result, "error", None)
    if isinstance(err, dict):
        return str(err.get("kind") or "hosted_call_failed")
    return "hosted_call_failed"


def _verify(payload: AnswerPayload, context: Sequence[Any]) -> tuple[ClaimVerification, ...]:
    labels, by_label = _chunks_by_label(context)
    return tuple(
        verify_answer_claims(payload, context_labels=labels, chunks_by_label=by_label)
    )


def answer_with_repair(
    question: str,
    context: Sequence[Any],
    *,
    gateway: Any = None,
    prompt_path: Path | str = DEFAULT_ANSWER_PROMPT_PATH,
    repair_prompt_path: Path | str = DEFAULT_REPAIR_PROMPT_PATH,
    models_path: Path | str = DEFAULT_MODELS_PATH,
    clock: Callable[[], datetime] | None = None,
    secrets: tuple[str, ...] = (),
    strict: bool = False,
) -> RepairDecision:
    """Generate a grounded answer with exactly one bounded repair attempt.

    ``strict=True`` selects the stricter regeneration contract (FR-VER-4 /
    P4-T05): the caller passes ``prompt_path=config/prompts/answer_strict_v1.txt``
    and the response_format schema is named ``answer_strict_v1`` for traceability.

    Flow: initial answer call → classify. ``ok`` runs the P4-T03 structural +
    quote gate and returns. A ``schema`` violation is first offered a
    deterministic fix — ``shorten_overlength_quotes`` applies D-P4-03's one
    permitted reword (verbatim-prefix truncation) in code, with no gateway
    call, and returns as ``quote_shortened`` when that fully validates.
    Remaining ``syntax``/``schema`` failures spend the single repair call
    (invalid output + schema + allowed context), then re-classify and re-run
    the gate on the repaired payload. A second invalid result, or any transport
    failure, is a terminal visible failure with ``payload=None`` — the failed
    answer text is never displayed.
    """
    clock = clock or (lambda: datetime.now(UTC))
    created_at = clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")

    answer_prompt = load_answer_prompt(prompt_path)
    repair_prompt = load_repair_prompt(repair_prompt_path)
    settings = load_answer_settings(models_path)

    context = list(context) if context is not None else []
    calls: list[dict[str, Any]] = []
    initial_output: str | None = None
    repair_output: str | None = None

    if gateway is None:
        record = _build_record(
            status="unavailable",
            repair_attempted=False,
            repair_status="unavailable",
            error_kind=None,
            error_message="no_gateway",
            repair_error_kind=None,
            repair_error_message=None,
            initial_output=None,
            repair_output=None,
            calls=[],
            claim_results=(),
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )
        return RepairDecision(
            status="unavailable",
            payload=None,
            repair_attempted=False,
            repair_status="unavailable",
            error_kind=None,
            error_message="no_gateway",
            repair_error_kind=None,
            repair_error_message=None,
            claim_results=(),
            gateway_calls=0,
            prompt_version=answer_prompt.version,
            repair_prompt_version=repair_prompt.version,
            record=record,
        )

    # -- initial answer call -------------------------------------------------
    body = build_answer_body(
        question, context, prompt=answer_prompt, settings=settings, strict=strict
    )
    result = gateway.call("answer", body)
    calls.append(_call_audit("initial", result))
    if not result.ok:
        return _terminal(
            status="failed",
            repair_attempted=False,
            repair_status="initial_call_failed",
            error_kind=_error_kind(result),
            error_message=str(getattr(result, "error", None)),
            repair_error_kind=None,
            repair_error_message=None,
            initial_output=None,
            repair_output=None,
            calls=calls,
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )

    initial_output = _extract_content(result.body)
    kind, payload, message = classify_answer_output(initial_output)
    if kind == "ok" and payload is not None:
        claim_results = _verify(payload, context)
        return _ok(
            payload=payload,
            claim_results=claim_results,
            repair_attempted=False,
            repair_status="not_needed",
            error_kind=None,
            error_message=None,
            repair_error_kind=None,
            repair_error_message=None,
            initial_output=initial_output,
            repair_output=None,
            calls=calls,
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )
    if kind == "schema":
        # D-P4-03's one permitted reword, applied in code before spending the
        # repair call: the 2026-12-21 corpus re-run showed the repair model
        # sometimes ignores the shortening instruction outright (items
        # 084/006/007 returned character-identical repairs). Truncate
        # over-length quotes to their verbatim prefix; only fall through to
        # the model repair when the payload still fails for other reasons.
        shortened = shorten_overlength_quotes(initial_output)
        if shortened is not None:
            short_kind, short_payload, _short_message = classify_answer_output(shortened)
            if short_kind == "ok" and short_payload is not None:
                claim_results = _verify(short_payload, context)
                return _ok(
                    payload=short_payload,
                    claim_results=claim_results,
                    repair_attempted=False,
                    repair_status="quote_shortened",
                    error_kind="schema",
                    error_message=message,
                    repair_error_kind=None,
                    repair_error_message=None,
                    initial_output=initial_output,
                    repair_output=shortened,
                    calls=calls,
                    answer_prompt=answer_prompt,
                    repair_prompt=repair_prompt,
                    settings=settings,
                    created_at=created_at,
                    secrets=secrets,
                )
    if kind == "no_content":
        return _terminal(
            status="failed",
            repair_attempted=False,
            repair_status="initial_no_content",
            error_kind="no_content",
            error_message=message,
            repair_error_kind=None,
            repair_error_message=None,
            initial_output=initial_output,
            repair_output=None,
            calls=calls,
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )

    # -- exactly one bounded repair attempt ----------------------------------
    # kind/message carry the initial classification so a schema repair gets
    # the shortening permission and the concrete validation errors (D-P4-03).
    repair_body = build_repair_body(
        initial_output or "",
        repair_prompt=repair_prompt,
        settings=settings,
        context=context,
        kind=kind,
        message=message,
    )
    repair_result = gateway.call("answer", repair_body)
    calls.append(_call_audit("repair", repair_result))
    if not repair_result.ok:
        return _terminal(
            status="failed",
            repair_attempted=True,
            repair_status="repair_call_failed",
            error_kind=kind,
            error_message=message,
            repair_error_kind=_error_kind(repair_result),
            repair_error_message=str(getattr(repair_result, "error", None)),
            initial_output=initial_output,
            repair_output=None,
            calls=calls,
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )

    repair_output = _extract_content(repair_result.body)
    repair_kind, repaired_payload, repair_message = classify_answer_output(repair_output)
    if repair_kind == "ok" and repaired_payload is not None:
        claim_results = _verify(repaired_payload, context)
        return _ok(
            payload=repaired_payload,
            claim_results=claim_results,
            repair_attempted=True,
            repair_status="repaired",
            error_kind=kind,
            error_message=message,
            repair_error_kind=None,
            repair_error_message=None,
            initial_output=initial_output,
            repair_output=repair_output,
            calls=calls,
            answer_prompt=answer_prompt,
            repair_prompt=repair_prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )

    # second invalid result (or no content) → terminal visible failure
    return _terminal(
        status="failed",
        repair_attempted=True,
        repair_status="repair_invalid",
        error_kind=kind,
        error_message=message,
        repair_error_kind=repair_kind,
        repair_error_message=repair_message,
        initial_output=initial_output,
        repair_output=repair_output,
        calls=calls,
        answer_prompt=answer_prompt,
        repair_prompt=repair_prompt,
        settings=settings,
        created_at=created_at,
        secrets=secrets,
    )


def _ok(
    *, payload, claim_results, repair_attempted, repair_status, error_kind, error_message,
    repair_error_kind, repair_error_message, initial_output, repair_output, calls,
    answer_prompt, repair_prompt, settings, created_at, secrets,
) -> RepairDecision:
    record = _build_record(
        status="ok",
        repair_attempted=repair_attempted,
        repair_status=repair_status,
        error_kind=error_kind,
        error_message=error_message,
        repair_error_kind=repair_error_kind,
        repair_error_message=repair_error_message,
        initial_output=initial_output,
        repair_output=repair_output,
        calls=calls,
        claim_results=claim_results,
        answer_prompt=answer_prompt,
        repair_prompt=repair_prompt,
        settings=settings,
        created_at=created_at,
        secrets=secrets,
    )
    return RepairDecision(
        status="ok",
        payload=payload,
        repair_attempted=repair_attempted,
        repair_status=repair_status,
        error_kind=error_kind,
        error_message=error_message,
        repair_error_kind=repair_error_kind,
        repair_error_message=repair_error_message,
        claim_results=claim_results,
        gateway_calls=len(calls),
        prompt_version=answer_prompt.version,
        repair_prompt_version=repair_prompt.version,
        record=record,
    )


def _terminal(
    *, status, repair_attempted, repair_status, error_kind, error_message,
    repair_error_kind, repair_error_message, initial_output, repair_output, calls,
    answer_prompt, repair_prompt, settings, created_at, secrets,
) -> RepairDecision:
    record = _build_record(
        status=status,
        repair_attempted=repair_attempted,
        repair_status=repair_status,
        error_kind=error_kind,
        error_message=error_message,
        repair_error_kind=repair_error_kind,
        repair_error_message=repair_error_message,
        initial_output=initial_output,
        repair_output=repair_output,
        calls=calls,
        claim_results=(),
        answer_prompt=answer_prompt,
        repair_prompt=repair_prompt,
        settings=settings,
        created_at=created_at,
        secrets=secrets,
    )
    return RepairDecision(
        status=status,
        payload=None,
        repair_attempted=repair_attempted,
        repair_status=repair_status,
        error_kind=error_kind,
        error_message=error_message,
        repair_error_kind=repair_error_kind,
        repair_error_message=repair_error_message,
        claim_results=(),
        gateway_calls=len(calls),
        prompt_version=answer_prompt.version,
        repair_prompt_version=repair_prompt.version,
        record=record,
    )


def _claim_summaries(claim_results: Sequence[ClaimVerification]) -> list[dict[str, Any]]:
    return [
        {
            "claim_index": c.claim_index,
            "status": c.status,
            "reason": c.reason,
            "ratio": (c.quote_result.ratio if c.quote_result else None),
        }
        for c in claim_results
    ]


def _build_record(
    *, status, repair_attempted, repair_status, error_kind, error_message,
    repair_error_kind, repair_error_message, initial_output, repair_output, calls,
    claim_results, answer_prompt, repair_prompt, settings, created_at, secrets,
) -> dict[str, Any]:
    raw = {
        "schema_version": 1,
        "task": "P4-T02",
        "status": status,
        "repair_attempted": repair_attempted,
        "repair_status": repair_status,
        "error_kind": error_kind,
        "error_message": error_message,
        "repair_error_kind": repair_error_kind,
        "repair_error_message": repair_error_message,
        # Raw outputs are audit-only (document privacy): persisted redacted,
        # never rendered. Display reads RepairDecision.payload, not these.
        "initial_output": initial_output,
        "repair_output": repair_output,
        "calls": list(calls),
        "gateway_calls": len(calls),
        "claims": _claim_summaries(claim_results),
        "prompt_version": answer_prompt.version,
        "repair_prompt_version": repair_prompt.version,
        "config_identity": answer_config_identity(answer_prompt.version, settings),
        "created_at": created_at,
    }
    return redact(raw, secrets=secrets)


def append_repair_record(record: dict[str, Any], path: Path | str) -> None:
    """Append one redacted repair record as a JSON line (audit trail)."""
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
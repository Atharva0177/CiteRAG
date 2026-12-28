"""P4-T04: batched entailment verification (FR-VER-3, D-F08 stage 3).

One batched verify call per answer carries **all** claims that survived the
structural + quote gate (P4-T03) together, judged by the frozen
``roles.verify`` settings — ``nvidia/nemotron-3.5-lightning-30b-a3b`` (the
measured-latency 2026-12-22 switch from ``qwen/qwen4-35b-a3b``, D-P5-04;
itself the 2026-12-19 switch from ``z-ai/glm-5.3-flash``, D-P4-02; see
``switched_from`` in ``config/models.yaml``). Verifier JSON stays prompted
(the D-P5-04 probe validated the prompted shape on Lightning;
``proof/P5/verify_lightning_probe.json``), so the exact shape is enforced
offline by ``apps/api/verifier/schemas.py``.

Contract notes:

- Quote-stage failures stay independently ``unsupported`` (T03) and never
  consume a verify call; the batched request keeps the original claim_index
  space (D-F07), so verdicts map 1:1 onto T03 results for P4-T05.
- Invalid verifier output is terminal — there is no repair budget for the
  verifier (D-F07 scopes repair to answer JSON validity). Fail-closed: a
  claim without a validated verdict is ``unavailable`` and can never display
  as supported.
- On verify slowness/rate limiting the gateway itself executes the named
  Lightning fallback (same payload); when that fallback also fails, this
  module runs **one bounded retry round** at the configured lower claim
  batch size (``roles.verify.fallback.claim_batch_size``), each batch its
  own gateway call (so each may fall back independently). Transport failures
  without a triggered fallback never retry.
- Raw/parsed verifier output, model, fallback audit, per-claim reasons, and
  latency are persisted in a redacted, deterministic ``record`` (audit only —
  never displayed; the display-safe fields are ``entailments`` + ``status``).

The gateway is injected; nothing here calls a provider directly, so the
offline test suite spends no quota.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from apps.api.observability import redact
from apps.api.schemas.answer import AnswerPayload
from apps.api.verifier.schemas import (
    VERDICTS,
    VERIFY_RESULTS_SCHEMA,
    VerifierSchemaError,
    VerifyVerdict,
    parse_verify_output,
)
from apps.api.verifier.structural import ClaimVerification, enumerate_claims, verify_answer_claims

__all__ = [
    "DEFAULT_CLAIM_BATCH_SIZE",
    "ENTAILMENT_STATUSES",
    "VerifyPromptError",
    "VerifyConfigError",
    "VerifyPrompt",
    "VerifySettings",
    "VerifyClaim",
    "ClaimEntailment",
    "EntailmentDecision",
    "load_verify_prompt",
    "load_verify_settings",
    "verify_config_identity",
    "build_verify_claims",
    "build_verify_body",
    "verify_entailment",
    "append_verifier_record",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VERIFY_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "verify.txt"
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# Lower claim batch size for the one bounded retry round after the gateway's
# Lightning fallback also failed (roles.verify.fallback.claim_batch_size wins).
DEFAULT_CLAIM_BATCH_SIZE = 2

# Closed status vocabulary for the combined claim outcome (P4-T05 consumes
# exactly these: supported/partial keep, unsupported removes, unavailable
# fails closed like unsupported).
ENTAILMENT_STATUSES = ("supported", "partial", "unsupported", "unavailable")

_VERSION_RE = re.compile(r"^#\s*version:\s*(\S+)\s*$", re.MULTILINE)


class VerifyPromptError(ValueError):
    """Verify prompt file is missing, unversioned, or empty."""


class VerifyConfigError(ValueError):
    """Verify request settings are missing or malformed in models config."""


@dataclass(frozen=True)
class VerifyPrompt:
    """Versioned verify prompt; comments (# lines) stay out of the body."""

    version: str
    template: str


@dataclass(frozen=True)
class VerifySettings:
    """Frozen verify request settings traced to config/models.yaml roles.verify."""

    model: str
    max_tokens: int
    enable_thinking: bool
    fallback_model: str | None
    fallback_claim_batch_size: int


@dataclass(frozen=True)
class VerifyClaim:
    """One claim as sent to the entailment verifier (original claim_index)."""

    claim_index: int
    text: str
    quote: str
    chunk_ids: tuple[str, ...]
    chunk_texts: tuple[tuple[str, str], ...]  # (label, cited chunk text)


@dataclass(frozen=True)
class ClaimEntailment:
    """Combined structural/quote + entailment outcome for one claim.

    ``status`` is the display/removal-facing vocabulary consumed by P4-T05:
    quote-stage failure → ``unsupported`` (stage ``quote``, no verdict);
    validated verdict → ``status == verdict``; no verdict (transport or
    invalid-output failure) → ``unavailable`` (fail-closed, D-F08).
    """

    claim_index: int
    stage: str  # "quote" | "entailment"
    quote_ok: bool
    quote_reason: str | None
    verdict: str | None  # supported | partial | unsupported | None
    reason: str | None
    status: str  # ENTAILMENT_STATUSES


@dataclass(frozen=True)
class EntailmentDecision:
    """Outcome of one answer's batched entailment verification.

    Display-safe fields (``status``, ``entailments``) never carry raw verifier
    output; raw/parsed outputs live only in ``record`` (audit, redacted).
    """

    status: str  # "ok" | "failed" | "unavailable"
    entailments: tuple[ClaimEntailment, ...]
    gateway_calls: int
    model: str
    prompt_version: str
    fallback: dict[str, Any] | None
    record: dict[str, Any] = field(default_factory=dict)


def load_verify_prompt(path: Path | str = DEFAULT_VERIFY_PROMPT_PATH) -> VerifyPrompt:
    """Load the versioned verify prompt (same ``# version:`` convention)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise VerifyPromptError(f"cannot read verify prompt {path}: {exc}") from exc
    match = _VERSION_RE.search(text)
    if match is None:
        raise VerifyPromptError(f"verify prompt {path} is missing a '# version:' header")
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    ).strip()
    if not body:
        raise VerifyPromptError(f"verify prompt {path} has an empty body")
    return VerifyPrompt(version=match.group(1), template=body)


def load_verify_settings(path: Path | str = DEFAULT_MODELS_PATH) -> VerifySettings:
    """Load roles.verify settings from the frozen models config."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        role = raw["roles"]["verify"]
        request = role["request"]
        fallback = role.get("fallback") or {}
        batch_raw = fallback.get("claim_batch_size", DEFAULT_CLAIM_BATCH_SIZE)
        if isinstance(batch_raw, bool) or not isinstance(batch_raw, int) or batch_raw < 1:
            raise VerifyConfigError(
                "roles.verify.fallback.claim_batch_size must be an integer >= 1"
            )
        thinking_raw = request["enable_thinking"]
        if not isinstance(thinking_raw, bool):
            raise VerifyConfigError("roles.verify.request.enable_thinking must be a boolean")
        return VerifySettings(
            model=str(role["model"]),
            max_tokens=int(request["max_tokens"]),
            enable_thinking=thinking_raw,
            fallback_model=str(fallback["model"]) if fallback.get("model") else None,
            fallback_claim_batch_size=int(batch_raw),
        )
    except VerifyConfigError:
        raise
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise VerifyConfigError(f"cannot load verify settings from {path}: {exc}") from exc


def verify_config_identity(prompt_version: str, settings: VerifySettings) -> dict[str, Any]:
    """Traceable identity for one verify config (mirrors the answer identity)."""
    return {
        "prompt_version": prompt_version,
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "enable_thinking": settings.enable_thinking,
        "fallback_model": settings.fallback_model,
        "fallback_claim_batch_size": settings.fallback_claim_batch_size,
    }


def build_verify_claims(
    claim_results: Sequence[ClaimVerification],
    payload: AnswerPayload,
    chunks_by_label: dict[str, str],
) -> list[VerifyClaim]:
    """Verify claims for every claim that passed the T03 structural+quote gate.

    Quote-stage failures are excluded (they stay independently unsupported);
    original claim indices are preserved (D-F07 claim_index space).
    """
    sentences = dict(enumerate_claims(payload))
    claims: list[VerifyClaim] = []
    for result in claim_results:
        if result.status != "verified":
            continue
        sentence = sentences[result.claim_index]
        chunk_texts = tuple(
            (cid, chunks_by_label[cid]) for cid in result.chunk_ids if cid in chunks_by_label
        )
        claims.append(VerifyClaim(
            claim_index=result.claim_index,
            text=sentence.text,
            quote=sentence.quote or "",
            chunk_ids=result.chunk_ids,
            chunk_texts=chunk_texts,
        ))
    return claims


def build_verify_body(
    claims: Sequence[VerifyClaim],
    *,
    prompt: VerifyPrompt,
    settings: VerifySettings,
) -> dict[str, Any]:
    """Frozen verify request body (P0-proven wire format, no response_format).

    All claims go in one batch with their quotes and the exact cited chunk
    text; the context block lists only chunks actually cited by the batch,
    deduplicated in first-citation order.
    """
    context_lines: list[str] = []
    seen: set[str] = set()
    for claim in claims:
        for label, text in claim.chunk_texts:
            if label not in seen:
                seen.add(label)
                context_lines.append(f"{label}: {text}")
    claim_lines = [
        f'{c.claim_index}. {c.text} | quote: "{c.quote}" | cites: {", ".join(c.chunk_ids)}'
        for c in claims
    ]
    # D-P5-05: enumerate the exact sent indices so the model copies them
    # instead of anchoring on an example index (084, eval_runs row 22).
    sent_indices = ", ".join(str(c.claim_index) for c in claims)
    user_content = (
        "Context:\n"
        + "\n".join(context_lines)
        + f"\n\nSent claim indices: {sent_indices}\n\nClaims:\n"
        + "\n".join(claim_lines)
    )
    return {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": prompt.template},
            {"role": "user", "content": user_content},
        ],
        "max_tokens": settings.max_tokens,
        "chat_template_kwargs": {"enable_thinking": settings.enable_thinking},
        "stream": False,
    }


def _chat_content(result_body: Any) -> str | None:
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


def _call_audit(phase: str, result: Any) -> dict[str, Any]:
    return {
        "phase": phase,
        "ok": bool(getattr(result, "ok", False)),
        "status_code": getattr(result, "status_code", None),
        "latency_ms": getattr(result, "latency_ms", None),
        "error": getattr(result, "error", None),
    }


def _combine(
    claim_results: Sequence[ClaimVerification],
    verdicts: dict[int, VerifyVerdict],
    failure_reason: str | None,
) -> tuple[ClaimEntailment, ...]:
    entries: list[ClaimEntailment] = []
    for result in claim_results:
        if result.status != "verified":
            entries.append(ClaimEntailment(
                claim_index=result.claim_index,
                stage="quote",
                quote_ok=False,
                quote_reason=result.reason,
                verdict=None,
                reason=result.reason,
                status="unsupported",
            ))
            continue
        verdict = verdicts.get(result.claim_index)
        if verdict is not None:
            entries.append(ClaimEntailment(
                claim_index=result.claim_index,
                stage="entailment",
                quote_ok=True,
                quote_reason=None,
                verdict=verdict.verdict,
                reason=verdict.reason,
                status=verdict.verdict,
            ))
        else:
            entries.append(ClaimEntailment(
                claim_index=result.claim_index,
                stage="entailment",
                quote_ok=True,
                quote_reason=None,
                verdict=None,
                reason=failure_reason,
                status="unavailable",
            ))
    return tuple(entries)


def verify_entailment(
    payload: AnswerPayload,
    *,
    context_labels: Sequence[str],
    chunks_by_label: dict[str, str],
    gateway: Any = None,
    prompt_path: Path | str = DEFAULT_VERIFY_PROMPT_PATH,
    models_path: Path | str = DEFAULT_MODELS_PATH,
    clock: Callable[[], datetime] | None = None,
    secrets: tuple[str, ...] = (),
    claim_batch_size: int | None = None,
) -> EntailmentDecision:
    """Run the D-F08 stage-3 entailment check over one answer's claims.

    Structural + quote gate first (P4-T03); then one batched verify call
    carries every surviving claim. Invalid verifier output is terminal
    (``failed``); a failed Lightning fallback triggers one bounded retry
    round at ``claim_batch_size`` (default: frozen
    ``roles.verify.fallback.claim_batch_size``); transport failures without a
    triggered fallback do not retry. Any claim left without a validated
    verdict is ``unavailable`` — fail-closed, never displayable as supported.
    """
    clock = clock or (lambda: datetime.now(UTC))
    created_at = clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")

    prompt = load_verify_prompt(prompt_path)
    settings = load_verify_settings(models_path)
    batch_size = (
        int(claim_batch_size) if claim_batch_size is not None
        else settings.fallback_claim_batch_size
    )
    if batch_size < 1:
        raise VerifyConfigError("claim_batch_size must be >= 1")

    claim_results = verify_answer_claims(
        payload, context_labels=context_labels, chunks_by_label=chunks_by_label
    )
    candidates = build_verify_claims(claim_results, payload, chunks_by_label)

    calls: list[dict[str, Any]] = []
    fallback_rounds: list[dict[str, Any]] = []
    batch_outputs: list[dict[str, Any]] = []
    verdicts: dict[int, VerifyVerdict] = {}
    raw_output: str | None = None
    fallback_audit: dict[str, Any] | None = None
    transport_failed = False
    error_message: str | None = None

    if not candidates:
        # Every claim failed structural/quote: independently unsupported,
        # and no verify call is spent (D-F08 stages fail closed upstream).
        return _decide(
            status="ok",
            claim_results=claim_results,
            verdicts=verdicts,
            failure_reason=None,
            calls=calls,
            fallback=fallback_audit,
            fallback_rounds=fallback_rounds,
            batch_outputs=batch_outputs,
            raw_output=raw_output,
            error_message=None,
            prompt=prompt,
            settings=settings,
            created_at=created_at,
            secrets=secrets,
        )

    if gateway is None:
        transport_failed = True
        error_message = "no_gateway"
    else:
        body = build_verify_body(candidates, prompt=prompt, settings=settings)
        result = gateway.call("verify", body)
        calls.append(_call_audit("batch", result))
        # The gateway executes the Lightning fallback internally on
        # timeout/429 — audit it on success (ok=True + fallback) and failure.
        fallback_audit = result.fallback
        if result.ok:
            raw_output = _chat_content(result.body)
            try:
                for verdict in parse_verify_output(
                    raw_output, expected_indices=[c.claim_index for c in candidates]
                ):
                    verdicts[verdict.claim_index] = verdict
            except VerifierSchemaError as exc:
                error_message = str(exc)
        else:
            transport_failed = True
            error_message = str(getattr(result, "error", None) or "hosted verify call failed")
            if fallback_audit and fallback_audit.get("triggered") and fallback_audit.get("executed"):
                # The gateway already tried Lightning with the same payload
                # and failed. One bounded module-level round at the lower
                # claim batch size (roles.verify.fallback).
                for batch in _batches(candidates, batch_size):
                    batch_body = build_verify_body(batch, prompt=prompt, settings=settings)
                    batch_result = gateway.call("verify", batch_body)
                    batch_indices = [c.claim_index for c in batch]
                    audit = _call_audit("fallback_batch", batch_result)
                    calls.append(audit)
                    fallback_rounds.append(
                        {"claim_indices": batch_indices,
                         **{k: v for k, v in audit.items() if k != "phase"}}
                    )
                    if batch_result.ok:
                        batch_output = _chat_content(batch_result.body)
                        batch_outputs.append(
                            {"claim_indices": batch_indices, "raw_output": batch_output}
                        )
                        try:
                            for verdict in parse_verify_output(
                                batch_output, expected_indices=batch_indices
                            ):
                                verdicts[verdict.claim_index] = verdict
                        except VerifierSchemaError as exc:
                            error_message = str(exc)
                    else:
                        transport_failed = True

    got_all = all(c.claim_index in verdicts for c in candidates)
    if got_all:
        status = "ok"
    elif transport_failed:
        status = "unavailable"
    else:
        status = "failed"
    failure_reason = error_message if not got_all else None

    return _decide(
        status=status,
        claim_results=claim_results,
        verdicts=verdicts,
        failure_reason=failure_reason,
        calls=calls,
        fallback=fallback_audit,
        fallback_rounds=fallback_rounds,
        batch_outputs=batch_outputs,
        raw_output=raw_output,
        error_message=error_message,
        prompt=prompt,
        settings=settings,
        created_at=created_at,
        secrets=secrets,
    )


def _batches(claims: Sequence[VerifyClaim], size: int) -> list[list[VerifyClaim]]:
    return [list(claims[i:i + size]) for i in range(0, len(claims), size)]


def _decide(
    *, status, claim_results, verdicts, failure_reason, calls, fallback,
    fallback_rounds, batch_outputs, raw_output, error_message, prompt, settings,
    created_at, secrets,
) -> EntailmentDecision:
    entailments = _combine(claim_results, verdicts, failure_reason)
    record = _build_record(
        status=status,
        entailments=entailments,
        calls=calls,
        fallback=fallback,
        fallback_rounds=fallback_rounds,
        batch_outputs=batch_outputs,
        raw_output=raw_output,
        error_message=error_message,
        prompt=prompt,
        settings=settings,
        created_at=created_at,
        secrets=secrets,
    )
    return EntailmentDecision(
        status=status,
        entailments=entailments,
        gateway_calls=len(calls),
        model=settings.model,
        prompt_version=prompt.version,
        fallback=fallback,
        record=record,
    )


def _build_record(
    *, status, entailments, calls, fallback, fallback_rounds, batch_outputs,
    raw_output, error_message, prompt, settings, created_at, secrets,
) -> dict[str, Any]:
    raw = {
        "schema_version": 1,
        "task": "P4-T04",
        "status": status,
        "error_message": error_message,
        "model": settings.model,
        # Raw verifier output is audit-only (document privacy): persisted
        # redacted, never rendered. Display reads EntailmentDecision.
        "raw_output": raw_output,
        "batch_outputs": list(batch_outputs),
        "calls": list(calls),
        "gateway_calls": len(calls),
        "fallback": fallback,
        "fallback_rounds": list(fallback_rounds),
        "claims": [
            {
                "claim_index": e.claim_index,
                "stage": e.stage,
                "quote_ok": e.quote_ok,
                "quote_reason": e.quote_reason,
                "verdict": e.verdict,
                "status": e.status,
                "reason": e.reason,
            }
            for e in entailments
        ],
        "prompt_version": prompt.version,
        "verifier_schema": VERIFY_RESULTS_SCHEMA,
        "verdicts": list(VERDICTS),
        "config_identity": verify_config_identity(prompt.version, settings),
        "created_at": created_at,
    }
    return redact(raw, secrets=secrets)


def append_verifier_record(record: dict[str, Any], path: Path | str) -> None:
    """Append one redacted verifier record as a JSON line (audit trail)."""
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
"""P4-T05: one-time strict regeneration orchestration (FR-VER-4, D-F08).

End-to-end grounded-answer pipeline, offline by construction (every hosted
call goes through the injected gateway):

1. generate + repair (P4-T02 ``answer_with_repair``);
2. verify (P4-T04 ``verify_entailment``, which re-runs the P4-T03
   structural + quote gate internally);
3. apply the removal/badge/refusal policy (P4-T05 ``apply_removal_policy``);
4. if **strictly more than 30%** of factual claims were removed — and not
   every claim (all-removed is a final refusal) — regenerate **once** under
   the stricter prompt (``config/prompts/answer_strict_v1.txt``) and apply
   the same structural, quote, and entailment checks to the second attempt.
   There is no third attempt, ever.

P4-T07 exposes the same pipeline as ``iter_pipeline_events``: a generator
that yields ``{"stage": "answering"|"verifying", "attempt": n}`` before each
stage and returns the ``PipelineDecision`` as its ``StopIteration`` value,
so the SSE chat route can interleave honest progress events without ever
duplicating the policy logic. ``generate_verified_answer`` is a thin wrapper
over it — the P4-T05 public API and behaviour are unchanged.

Honesty rules: pipeline-level failures (answer generation failure, verifier
invalid output/unavailable, no gateway) surface as a ``failure`` outcome
with ``display=None`` — nothing unverifiable displays, and a refusal never
carries a factual summary or a connective-only explanation. The audit
carries every attempt: prompt/repair/verifier statuses, removal counts, and
each removed claim with its reason (the P4 gate's removal list), redacted.
``verifier_records`` carries the redacted entailment record of every attempt
that ran the verifier (audit persistence for the chat trace), one per round.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.api.observability import redact
from apps.api.services.answer import (
    DEFAULT_MODELS_PATH,
    DEFAULT_PROMPT_PATH,
    DEFAULT_STRICT_PROMPT_PATH,
)
from apps.api.services.json_repair import DEFAULT_REPAIR_PROMPT_PATH, answer_with_repair
from apps.api.verifier.entailment import verify_entailment
from apps.api.verifier.policy import DisplayAnswer, apply_removal_policy

__all__ = [
    "PipelineDecision",
    "generate_verified_answer",
    "iter_pipeline_events",
    "append_pipeline_record",
]


@dataclass(frozen=True)
class PipelineDecision:
    """Outcome of the full generate → verify → policy pipeline.

    ``outcome`` is ``answer`` (display the ``display`` payload), ``refusal``
    (clear refusal, ``refusal_reason``), or ``failure`` (honest pipeline
    failure, ``error`` set, nothing displayed). ``regenerations`` counts the
    one permitted strict regeneration round (0 or 1). Additive P4-T07
    fields: ``verifier_records`` (redacted entailment records per attempt
    that ran the verifier) and ``gateway_calls`` (total hosted calls spent).
    """

    outcome: str
    display: DisplayAnswer | None
    refusal_reason: str | None
    error: str | None
    regenerations: int
    audit: dict[str, Any] = field(default_factory=dict)
    verifier_records: tuple[dict[str, Any], ...] = ()
    gateway_calls: int = 0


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


def _attempt_audit(
    *, attempt: int, repair, entail, policy
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "attempt": attempt,
        "prompt_version": repair.prompt_version,
        "answer_status": repair.status,
        "repair_status": repair.repair_status,
        "verifier_status": entail.status if entail else None,
        "outcome": None,
        "total_claims": None,
        "removed_count": None,
        "all_removed": None,
        "over_threshold": None,
        "removed": [],
        # P4-T08 item 083: per-call finish_reason/output_chars from the answer
        # pipeline, surfaced in the trace so truncation is diagnosable.
        "answer_calls": list(repair.record.get("calls", [])) if repair.record else [],
    }
    if policy is not None:
        entry.update({
            "outcome": policy.outcome,
            "total_claims": policy.total_claims,
            "removed_count": policy.removed_count,
            "all_removed": policy.all_removed,
            "over_threshold": policy.over_threshold,
            "removed": [
                {
                    "claim_index": r.claim_index,
                    "text": r.text,
                    "status": r.status,
                    "reason": r.reason,
                    "chunk_ids": list(r.chunk_ids),
                }
                for r in policy.display.removed
            ],
        })
    return entry


def iter_pipeline_events(
    question: str,
    context: Sequence[Any],
    *,
    gateway: Any = None,
    prompt_path: Path | str = DEFAULT_PROMPT_PATH,
    strict_prompt_path: Path | str = DEFAULT_STRICT_PROMPT_PATH,
    repair_prompt_path: Path | str = DEFAULT_REPAIR_PROMPT_PATH,
    models_path: Path | str = DEFAULT_MODELS_PATH,
    clock: Callable[[], datetime] | None = None,
    secrets: tuple[str, ...] = (),
    claim_batch_size: int | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream the pipeline, yielding one event per stage before it runs.

    Yields ``{"stage": "answering"|"verifying", "attempt": 1|2}`` immediately
    before each stage executes; the ``StopIteration`` value is the
    ``PipelineDecision`` (at most one regeneration round, ever).
    """
    clock = clock or (lambda: datetime.now(UTC))
    created_at = clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    labels, by_label = _chunks_by_label(context)

    attempts: list[dict[str, Any]] = []
    verifier_records: list[dict[str, Any]] = []
    pipeline_calls = 0

    for attempt in (1, 2):
        strict = attempt == 2
        regenerations = 1 if strict else 0  # the one permitted round, counted once

        yield {"stage": "answering", "attempt": attempt}
        repair = answer_with_repair(
            question,
            context,
            gateway=gateway,
            prompt_path=strict_prompt_path if strict else prompt_path,
            repair_prompt_path=repair_prompt_path,
            models_path=models_path,
            clock=clock,
            secrets=secrets,
            strict=strict,
        )
        pipeline_calls += int(getattr(repair, "gateway_calls", 0) or 0)
        if repair.status != "ok" or repair.payload is None:
            entry = _attempt_audit(attempt=attempt, repair=repair, entail=None, policy=None)
            entry["outcome"] = "failure"
            attempts.append(entry)
            error = repair.error_message or f"answer_generation_{repair.status}"
            return _failure(
                error=error,
                regenerations=regenerations,
                attempts=attempts,
                created_at=created_at,
                secrets=secrets,
                verifier_records=verifier_records,
                gateway_calls=pipeline_calls,
            )

        yield {"stage": "verifying", "attempt": attempt}
        entail = verify_entailment(
            repair.payload,
            context_labels=labels,
            chunks_by_label=by_label,
            gateway=gateway,
            models_path=models_path,
            clock=clock,
            secrets=secrets,
            claim_batch_size=claim_batch_size,
        )
        pipeline_calls += int(getattr(entail, "gateway_calls", 0) or 0)
        verifier_records.append(entail.record)
        if entail.status != "ok":
            entry = _attempt_audit(attempt=attempt, repair=repair, entail=entail, policy=None)
            entry["outcome"] = "failure"
            attempts.append(entry)
            detail = entail.record.get("error_message")
            error = f"verifier_{entail.status}" + (f": {detail}" if detail else "")
            return _failure(
                error=error,
                regenerations=regenerations,
                attempts=attempts,
                created_at=created_at,
                secrets=secrets,
                verifier_records=verifier_records,
                gateway_calls=pipeline_calls,
            )

        policy = apply_removal_policy(repair.payload, entail.entailments)
        entry = _attempt_audit(attempt=attempt, repair=repair, entail=entail, policy=policy)
        attempts.append(entry)

        if policy.outcome == "refusal":
            entry["outcome"] = "refusal"
            return PipelineDecision(
                outcome="refusal",
                display=policy.display,
                refusal_reason=policy.refusal_reason,
                error=None,
                regenerations=regenerations,
                audit=_build_audit(
                    outcome="refusal",
                    refusal_reason=policy.refusal_reason,
                    error=None,
                    regenerations=regenerations,
                    attempts=attempts,
                    created_at=created_at,
                    secrets=secrets,
                ),
                verifier_records=tuple(verifier_records),
                gateway_calls=pipeline_calls,
            )

        if policy.over_threshold and attempt == 1:
            # More than 30% removed → the one permitted strict regeneration.
            continue

        entry["outcome"] = "answer"
        return PipelineDecision(
            outcome="answer",
            display=policy.display,
            refusal_reason=None,
            error=None,
            regenerations=regenerations,
            audit=_build_audit(
                outcome="answer",
                refusal_reason=None,
                error=None,
                regenerations=regenerations,
                attempts=attempts,
                created_at=created_at,
                secrets=secrets,
            ),
            verifier_records=tuple(verifier_records),
            gateway_calls=pipeline_calls,
        )

    # Unreachable: attempt 2 returns in every branch above.
    raise AssertionError("pipeline exited without a decision")


def generate_verified_answer(
    question: str,
    context: Sequence[Any],
    *,
    gateway: Any = None,
    prompt_path: Path | str = DEFAULT_PROMPT_PATH,
    strict_prompt_path: Path | str = DEFAULT_STRICT_PROMPT_PATH,
    repair_prompt_path: Path | str = DEFAULT_REPAIR_PROMPT_PATH,
    models_path: Path | str = DEFAULT_MODELS_PATH,
    clock: Callable[[], datetime] | None = None,
    secrets: tuple[str, ...] = (),
    claim_batch_size: int | None = None,
) -> PipelineDecision:
    """Run the full verified-answer pipeline with at most one regeneration."""
    events = iter_pipeline_events(
        question,
        context,
        gateway=gateway,
        prompt_path=prompt_path,
        strict_prompt_path=strict_prompt_path,
        repair_prompt_path=repair_prompt_path,
        models_path=models_path,
        clock=clock,
        secrets=secrets,
        claim_batch_size=claim_batch_size,
    )
    while True:
        try:
            next(events)
        except StopIteration as stop:
            return stop.value


def _failure(
    *, error: str, regenerations: int, attempts: list[dict[str, Any]],
    created_at: str, secrets: tuple[str, ...],
    verifier_records: list[dict[str, Any]] | None = None,
    gateway_calls: int = 0,
) -> PipelineDecision:
    return PipelineDecision(
        outcome="failure",
        display=None,
        refusal_reason=None,
        error=error,
        regenerations=regenerations,
        audit=_build_audit(
            outcome="failure",
            refusal_reason=None,
            error=error,
            regenerations=regenerations,
            attempts=attempts,
            created_at=created_at,
            secrets=secrets,
        ),
        verifier_records=tuple(verifier_records or ()),
        gateway_calls=gateway_calls,
    )


def _build_audit(
    *, outcome, refusal_reason, error, regenerations, attempts, created_at, secrets
) -> dict[str, Any]:
    raw = {
        "schema_version": 1,
        "task": "P4-T05",
        "outcome": outcome,
        "refusal_reason": refusal_reason,
        "error": error,
        "regenerations": regenerations,
        "attempts": attempts,
        "created_at": created_at,
    }
    return redact(raw, secrets=secrets)


def append_pipeline_record(record: dict[str, Any], path: Path | str) -> None:
    """Append one redacted pipeline record as a JSON line (audit trail)."""
    line = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
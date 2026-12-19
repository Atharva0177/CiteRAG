"""P4-T05: removal, partial-badge, and refusal policy (FR-VER-4, D-F08).

Pure, offline decision layer over the P4-T04 combined claim outcomes:

- every claim whose status is ``unsupported`` or ``unavailable`` is REMOVED
  from the displayed answer (fail-closed: a claim without a validated
  verdict can never display); partial claims stay with a visible badge;
- removals are preserved in an audit (claim index, text, status, reason,
  chunk IDs) — the P4 gate lists every removed claim with its reason;
- if EVERY factual claim is removed → a clear refusal: no factual summary
  and no connective-only explanation is left behind;
- the >30% regeneration trigger is reported (strictly greater, computed
  with integer math: ``removed * 10 > total * 3``) but not executed here —
  ``apps/api/services/regenerate.py`` owns the one bounded regeneration;
- an abstained answer (``abstain=true``) is a refusal carrying the model's
  own reason; an answer with zero verifiable claims is also a refusal;
- the summary is composed only from claims surviving verification: if any
  claim was removed, the model's prose summary is untrusted (it may echo
  removed content) and is recomposed from the surviving claim texts; with
  no removals every claim survived and the model summary stands.

Connective sentences carry no facts (P4-T01) and are never removed;
paragraphs emptied by removals are dropped from the display.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from apps.api.schemas.answer import AnswerPayload
from apps.api.verifier.entailment import ClaimEntailment
from apps.api.verifier.structural import enumerate_claims

__all__ = [
    "REMOVAL_STATUSES",
    "KEEP_STATUSES",
    "PARTIAL_BADGE",
    "RemovedClaim",
    "DisplaySentence",
    "DisplayAnswer",
    "PolicyDecision",
    "apply_removal_policy",
]

# Claim statuses removed from display (unavailable fails closed, D-F08).
REMOVAL_STATUSES = ("unsupported", "unavailable")
KEEP_STATUSES = ("supported", "partial")
PARTIAL_BADGE = "partial"


@dataclass(frozen=True)
class RemovedClaim:
    """Audit entry for one claim removed by the verification policy."""

    claim_index: int
    text: str
    status: str  # unsupported | unavailable
    reason: str | None
    chunk_ids: tuple[str, ...]


@dataclass(frozen=True)
class DisplaySentence:
    """One displayed sentence with its visible badge state (FR-UI-5)."""

    paragraph_index: int
    sentence_index: int
    text: str
    type: str  # claim | connective
    chunk_ids: tuple[str, ...]
    quote: str | None
    badge: str | None  # "partial" for retained partial claims, else None
    claim_index: int | None = None  # enumerate_claims document order (P4-T07)


@dataclass(frozen=True)
class DisplayAnswer:
    """Display-safe answer after the removal policy (never carries audit-only
    raw model output; removals are the audit, kept for the P4 gate)."""

    refused: bool
    refusal_reason: str | None
    summary: str | None
    paragraphs: tuple[tuple[DisplaySentence, ...], ...]
    removed: tuple[RemovedClaim, ...]
    total_claims: int
    removed_count: int
    partial_count: int


@dataclass(frozen=True)
class PolicyDecision:
    """Policy outcome plus the regeneration trigger stats (orchestrator acts)."""

    outcome: str  # "answer" | "refusal"
    refusal_reason: str | None
    display: DisplayAnswer
    total_claims: int
    removed_count: int
    all_removed: bool
    over_threshold: bool  # strictly more than 30% of factual claims removed


def _display_from(
    payload: AnswerPayload,
    statuses: dict[int, str],
    entries: dict[int, ClaimEntailment],
) -> tuple[tuple[tuple[DisplaySentence, ...], ...], tuple[RemovedClaim, ...], int]:
    paragraphs: list[tuple[DisplaySentence, ...]] = []
    removed: list[RemovedClaim] = []
    partial_count = 0
    claim_no = 0  # claims-only document order — same numbering as enumerate_claims
    for p_idx, paragraph in enumerate(payload.paragraphs):
        kept: list[DisplaySentence] = []
        for s_idx, sentence in enumerate(paragraph):
            if sentence.type == "claim":
                index = claim_no
                claim_no += 1
                status = statuses.get(index, "unavailable")
                if status in REMOVAL_STATUSES:
                    entry = entries.get(index)
                    removed.append(RemovedClaim(
                        claim_index=index,
                        text=sentence.text,
                        status=status,
                        reason=(entry.reason if entry else None),
                        chunk_ids=sentence.chunk_ids,
                    ))
                    continue
                badge = PARTIAL_BADGE if status == "partial" else None
                if badge:
                    partial_count += 1
                kept.append(DisplaySentence(
                    paragraph_index=p_idx,
                    sentence_index=s_idx,
                    text=sentence.text,
                    type=sentence.type,
                    chunk_ids=sentence.chunk_ids,
                    quote=sentence.quote,
                    badge=badge,
                    claim_index=index,
                ))
            else:
                # Connectives carry no facts (P4-T01) and are never removed.
                kept.append(DisplaySentence(
                    paragraph_index=p_idx,
                    sentence_index=s_idx,
                    text=sentence.text,
                    type=sentence.type,
                    chunk_ids=sentence.chunk_ids,
                    quote=sentence.quote,
                    badge=None,
                ))
        if kept:
            paragraphs.append(tuple(kept))
    return tuple(paragraphs), tuple(removed), partial_count


def apply_removal_policy(
    payload: AnswerPayload, entailments: Sequence[ClaimEntailment]
) -> PolicyDecision:
    """Apply the FR-VER-4 removal/badge/refusal policy to one verified answer."""
    entries = {e.claim_index: e for e in entailments}
    sentences = list(enumerate_claims(payload))
    statuses = {index: (entries[index].status if index in entries else "unavailable")
                for index, _ in sentences}
    total = len(sentences)
    removed_count = sum(1 for s in statuses.values() if s in REMOVAL_STATUSES)

    if payload.abstain:
        display = DisplayAnswer(
            refused=True,
            refusal_reason=payload.abstain_reason,
            summary=None,
            paragraphs=(),
            removed=(),
            total_claims=0,
            removed_count=0,
            partial_count=0,
        )
        return PolicyDecision(
            outcome="refusal",
            refusal_reason=payload.abstain_reason,
            display=display,
            total_claims=0,
            removed_count=0,
            all_removed=False,
            over_threshold=False,
        )

    if total == 0:
        reason = "the answer contained no verifiable factual claims"
        display = DisplayAnswer(
            refused=True, refusal_reason=reason, summary=None, paragraphs=(),
            removed=(), total_claims=0, removed_count=0, partial_count=0,
        )
        return PolicyDecision(
            outcome="refusal", refusal_reason=reason, display=display,
            total_claims=0, removed_count=0, all_removed=False, over_threshold=False,
        )

    all_removed = removed_count == total
    over_threshold = removed_count * 10 > total * 3  # strictly more than 30%

    if all_removed:
        reason = (
            f"verification removed all {total} factual claims; "
            f"the context cannot support a grounded answer"
        )
        _, removed, partial_count = _display_from(payload, statuses, entries)
        display = DisplayAnswer(
            refused=True, refusal_reason=reason, summary=None, paragraphs=(),
            removed=removed, total_claims=total, removed_count=removed_count,
            partial_count=partial_count,
        )
        return PolicyDecision(
            outcome="refusal", refusal_reason=reason, display=display,
            total_claims=total, removed_count=removed_count,
            all_removed=True, over_threshold=over_threshold,
        )

    display_paragraphs, removed, partial_count = _display_from(
        payload, statuses, entries
    )
    if removed:
        # The model's summary prose is untrusted once anything was removed;
        # recompose strictly from the surviving claim texts (D-F08).
        kept_texts = [s.text for index, s in sentences if statuses[index] not in REMOVAL_STATUSES]
        summary = " ".join(kept_texts) if kept_texts else None
    else:
        summary = payload.summary
    display = DisplayAnswer(
        refused=False, refusal_reason=None, summary=summary,
        paragraphs=display_paragraphs, removed=removed,
        total_claims=total, removed_count=removed_count, partial_count=partial_count,
    )
    return PolicyDecision(
        outcome="answer", refusal_reason=None, display=display,
        total_claims=total, removed_count=removed_count,
        all_removed=False, over_threshold=over_threshold,
    )
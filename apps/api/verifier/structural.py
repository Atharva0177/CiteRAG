"""P4-T03: structural verification and the claim-level evidence gate.

FR-VER-1: JSON valid, claim/connective fields valid, and every cited chunk ID
present in the provided C1–C8 context — hallucinated IDs are rejected.
FR-VER-2 is applied per claim in ``verify_answer_claims``: the quote is
compared only against the text of the chunks the claim cites, and a failed
structural check OR a failed quote match marks the claim ``unsupported`` with
a deterministic reason. P4-T05 policy and P4-T04 entailment consume exactly
these statuses; a claim that fails here can never reach the display path as
supported (D-F08).

Claim enumeration is stable: claims (never connectives) numbered 0..n-1 in
document order — the same indices P4-T04's verifier ``claim_index`` values
and P4-T05's removal records use (D-F07).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from apps.api.schemas.answer import MAX_QUOTE_WORDS, AnswerPayload, AnswerSentence
from apps.api.verifier.quotes import QuoteMatch, match_quote

__all__ = [
    "StructuralFailure",
    "StructuralReport",
    "ClaimVerification",
    "enumerate_claims",
    "verify_structure",
    "verify_answer_claims",
]


@dataclass(frozen=True)
class StructuralFailure:
    claim_index: int
    reason: str


@dataclass(frozen=True)
class StructuralReport:
    ok: bool
    failures: tuple[StructuralFailure, ...]


@dataclass(frozen=True)
class ClaimVerification:
    """One claim's structural + quote-stage outcome (entailment layers on top)."""

    claim_index: int
    chunk_ids: tuple[str, ...]
    structural_ok: bool
    quote_result: QuoteMatch | None
    status: str  # "verified" | "unsupported"
    reason: str | None


def enumerate_claims(payload: AnswerPayload) -> list[tuple[int, AnswerSentence]]:
    """Claims only, document order, indexed 0..n-1 (D-F07 claim_index)."""
    claims: list[tuple[int, AnswerSentence]] = []
    for paragraph in payload.paragraphs:
        for sentence in paragraph:
            if sentence.type == "claim":
                claims.append((len(claims), sentence))
    return claims


def verify_structure(payload: AnswerPayload, *, context_labels: Iterable[str]) -> StructuralReport:
    """FR-VER-1: cited IDs must be in the provided context; fields stay valid."""
    labels = set(context_labels)
    failures: list[StructuralFailure] = []
    for index, sentence in enumerate_claims(payload):
        for chunk_id in sentence.chunk_ids:
            if chunk_id not in labels:
                failures.append(StructuralFailure(
                    claim_index=index,
                    reason=(
                        f"claim {index} cites {chunk_id} which is not in the provided "
                        f"context (labels: {sorted(labels)})"
                    ),
                ))
        if not sentence.chunk_ids:
            failures.append(StructuralFailure(
                claim_index=index, reason=f"claim {index} cites no chunk IDs"))
        if not sentence.quote or not sentence.quote.strip():
            failures.append(StructuralFailure(
                claim_index=index, reason=f"claim {index} carries no quote"))
        elif len(sentence.quote.split()) > MAX_QUOTE_WORDS:
            failures.append(StructuralFailure(
                claim_index=index,
                reason=f"claim {index} quote exceeds {MAX_QUOTE_WORDS} words",
            ))
    return StructuralReport(ok=not failures, failures=tuple(failures))


def verify_answer_claims(
    payload: AnswerPayload,
    *,
    context_labels: Iterable[str],
    chunks_by_label: Mapping[str, str],
) -> list[ClaimVerification]:
    """Structural + quote-stage gate for every claim, in stable order.

    ``chunks_by_label`` maps each provided context label (C1..) to the exact
    chunk text. A multi-citation claim's quote must match at least one cited
    chunk (the best ratio wins); every cited ID must still exist in the
    context. Any structural failure or failed quote → ``unsupported`` with a
    deterministic reason; nothing here can be displayed as supported unless
    both stages pass (D-F08).
    """
    labels = set(context_labels)
    results: list[ClaimVerification] = []
    for index, sentence in enumerate_claims(payload):
        reasons: list[str] = []
        structural_ok = True

        cited = [cid for cid in sentence.chunk_ids if cid in labels]
        hallucinated = [cid for cid in sentence.chunk_ids if cid not in labels]
        if hallucinated:
            structural_ok = False
            reasons.append(
                f"cited IDs not in provided context: {', '.join(hallucinated)}"
            )
        if not sentence.chunk_ids:
            structural_ok = False
            reasons.append("claim cites no chunk IDs")
        quote = sentence.quote or ""
        if not quote.strip():
            structural_ok = False
            reasons.append("claim carries no quote")
        elif len(quote.split()) > MAX_QUOTE_WORDS:
            structural_ok = False
            reasons.append(f"quote exceeds {MAX_QUOTE_WORDS} words")

        quote_result: QuoteMatch | None = None
        if structural_ok and cited:
            best: QuoteMatch | None = None
            missing: list[str] = []
            for cid in cited:
                text = chunks_by_label.get(cid)
                if text is None:
                    missing.append(cid)
                    continue
                candidate = match_quote(quote, chunk_text=text)
                if candidate.matched:
                    best = candidate
                    break
                if best is None or candidate.ratio > best.ratio:
                    best = candidate
            if missing:
                structural_ok = False
                reasons.append(f"cited chunks missing from context: {', '.join(missing)}")
            elif best is None:
                structural_ok = False
                reasons.append("no cited chunk text available to verify the quote")
            else:
                quote_result = best
                if not best.matched:
                    structural_ok = False
                    reasons.append(best.reason or "quote failed match")

        results.append(ClaimVerification(
            claim_index=index,
            chunk_ids=sentence.chunk_ids,
            structural_ok=structural_ok,
            quote_result=quote_result,
            status="verified" if structural_ok else "unsupported",
            reason="; ".join(reasons) if reasons else None,
        ))
    return results
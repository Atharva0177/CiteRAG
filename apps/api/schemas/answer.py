"""P4-T01: exact answer JSON contract validation (PRD §10, D-F07) — offline.

Pure validator for the grounded answer payload. It enforces the exact shape
from PRD §10 / D-F07 and rejects, with all violations collected into one
error (so P4-T02 repair can classify them):

- missing/extra top-level or sentence keys (exact shape only);
- claims without at least one chunk ID or without a quote (missing evidence);
- connectives that carry chunk IDs, quotes, or chunk-ID labels inside their
  text (factual connectives; TASKS P4-T01 step 2 "no facts, IDs, or quote");
- quotes over 25 words (FR-GEN-3);
- unknown sentence types;
- malformed paragraphs (not a list of non-empty lists of well-formed sentences);
- unsupported abstention combinations (abstain without a reason, a reason on
  a non-abstained answer, or an abstained answer carrying summary prose or
  paragraphs);
- chunk IDs that are not C-labels (``C1``.., the model-facing context labels
  from P3-T04; database IDs never appear in answers).

Quote-vs-chunk text matching and context membership are P4-T03 (FR-VER-1/2);
this module checks shape and evidence presence only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "AnswerSchemaError",
    "AnswerSentence",
    "AnswerPayload",
    "validate_answer_payload",
    "MAX_QUOTE_WORDS",
]

MAX_QUOTE_WORDS = 25
SENTENCE_TYPES = ("claim", "connective")

_TOP_KEYS = {"abstain", "abstain_reason", "summary", "paragraphs"}
_SENTENCE_KEYS = {"text", "type", "chunk_ids", "quote"}
_CHUNK_ID_RE = re.compile(r"^C[1-9][0-9]*$")
# C-label mentioned inside prose (connective text must carry no IDs, TASKS
# P4-T01 step 2). Case-sensitive: labels are always "C1".."C8" uppercase.
_C_LABEL_IN_TEXT_RE = re.compile(r"\bC[1-9][0-9]*\b")


class AnswerSchemaError(ValueError):
    """Answer payload violates the exact PRD §10 / D-F07 contract."""


@dataclass(frozen=True)
class AnswerSentence:
    text: str
    type: str
    chunk_ids: tuple[str, ...]
    quote: str | None


@dataclass(frozen=True)
class AnswerPayload:
    abstain: bool
    abstain_reason: str | None
    summary: str
    paragraphs: tuple[tuple[AnswerSentence, ...], ...]


def _check_sentence(value: object, where: str, errors: list[str]) -> AnswerSentence | None:
    if not isinstance(value, dict):
        errors.append(f"{where}: sentence must be an object")
        return None
    missing = _SENTENCE_KEYS - set(value)
    extra = set(value) - _SENTENCE_KEYS
    if missing:
        errors.append(f"{where}: missing keys {sorted(missing)}")
    if extra:
        errors.append(f"{where}: unknown keys {sorted(extra)}")
    if missing or extra:
        return None

    text = value["text"]
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{where}: text must be a non-empty string")
        text = "" if not isinstance(text, str) else text

    sentence_type = value["type"]
    if sentence_type not in SENTENCE_TYPES:
        errors.append(f"{where}: unknown sentence type {sentence_type!r}")
        return None

    chunk_ids = value["chunk_ids"]
    if not isinstance(chunk_ids, list) or not all(isinstance(c, str) for c in chunk_ids):
        errors.append(f"{where}: chunk_ids must be a list of strings")
        return None
    for cid in chunk_ids:
        if not _CHUNK_ID_RE.match(cid):
            errors.append(f"{where}: chunk_id {cid!r} is not a C-label (C1, C2, ...)")

    quote = value["quote"]
    if sentence_type == "claim":
        if not chunk_ids:
            errors.append(f"{where}: claim needs at least one chunk ID")
        if not isinstance(quote, str) or not quote.strip():
            errors.append(f"{where}: claim needs a verbatim quote")
        elif len(quote.split()) > MAX_QUOTE_WORDS:
            errors.append(
                f"{where}: quote has {len(quote.split())} words (max {MAX_QUOTE_WORDS})"
            )
    else:  # connective — factual connectives are rejected (D-F07)
        if chunk_ids:
            errors.append(f"{where}: connective carries chunk_ids (factual connective)")
        if quote is not None:
            errors.append(f"{where}: connective carries a quote (factual connective)")
        if _C_LABEL_IN_TEXT_RE.search(text):
            errors.append(
                f"{where}: connective text mentions a chunk ID (factual connective)"
            )

    return AnswerSentence(
        text=text,
        type=str(sentence_type),
        chunk_ids=tuple(chunk_ids),
        quote=quote if isinstance(quote, str) else None,
    )


def validate_answer_payload(payload: object) -> AnswerPayload:
    """Validate one answer JSON object; raise ``AnswerSchemaError`` on any violation."""
    errors: list[str] = []
    if not isinstance(payload, dict):
        raise AnswerSchemaError("answer payload must be a JSON object")

    missing = _TOP_KEYS - set(payload)
    extra = set(payload) - _TOP_KEYS
    if missing:
        errors.append(f"missing top-level keys {sorted(missing)}")
    if extra:
        errors.append(f"unknown top-level keys {sorted(extra)}")
    if missing or extra:
        raise AnswerSchemaError("; ".join(errors))

    abstain = payload["abstain"]
    if not isinstance(abstain, bool):
        errors.append("abstain must be a boolean")
        abstain = False
    reason = payload["abstain_reason"]
    if reason is not None and not isinstance(reason, str):
        errors.append("abstain_reason must be a string or null")
        reason = None
    summary = payload["summary"]
    if not isinstance(summary, str):
        errors.append("summary must be a string")
        summary = ""

    # Abstention combinations (D-F07): a reason pairs with abstain=true only,
    # and an abstained answer carries no prose or paragraphs.
    if abstain:
        if not reason or not reason.strip():
            errors.append("abstain=true requires a non-empty abstain_reason")
        if summary.strip():
            errors.append("abstain=true requires an empty summary")
    elif reason is not None:
        errors.append("abstain=false requires abstain_reason to be null")

    paragraphs_raw = payload["paragraphs"]
    paragraphs: list[tuple[AnswerSentence, ...]] = []
    if not isinstance(paragraphs_raw, list):
        errors.append("paragraphs must be a list of paragraphs")
    else:
        if abstain and paragraphs_raw:
            errors.append("abstain=true requires empty paragraphs")
        for p_idx, paragraph in enumerate(paragraphs_raw):
            where = f"paragraphs[{p_idx}]"
            if not isinstance(paragraph, list):
                errors.append(f"{where}: paragraph must be a list of sentences")
                continue
            if not paragraph:
                errors.append(f"{where}: paragraph is empty")
                continue
            sentences = []
            for s_idx, sentence in enumerate(paragraph):
                checked = _check_sentence(sentence, f"{where}[{s_idx}]", errors)
                if checked is not None:
                    sentences.append(checked)
            paragraphs.append(tuple(sentences))

    if errors:
        raise AnswerSchemaError("; ".join(errors))

    return AnswerPayload(
        abstain=bool(abstain),
        abstain_reason=reason,
        summary=summary,
        paragraphs=tuple(paragraphs),
    )
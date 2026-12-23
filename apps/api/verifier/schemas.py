"""P4-T04: strict verifier-output contract (FR-VER-3, D-F08 stage 3) — offline.

Pure validator for the batched entailment verifier's JSON output. The frozen
``roles.verify`` contract keeps verifier JSON prompted (the D-P5-04 probe
validated the prompted shape on the current verify model
``nvidia/nemotron-3.5-lightning-30b-a3b``, whose API reference lists no
``response_format`` field), so — unlike the answer role — the exact shape is
enforced here instead of by the provider:

- root must be exactly ``{"results": [...]}`` — no extra keys;
- every entry must have exactly ``claim_index``, ``verdict``, ``reason``;
- ``claim_index`` must be a true integer (not a string, not a bool) naming a
  claim that was actually sent — duplicates and out-of-range indices are
  rejected, and the entries must cover every sent claim exactly once
  (one-to-one coverage; a mismatched answer context fails closed);
- ``verdict`` must be one of supported / partial / unsupported;
- ``reason`` must be a non-empty single line.

All violations are collected into one ``VerifierSchemaError`` (mirroring the
answer-schema style). Invalid verifier output is terminal: there is no repair
budget for the verifier (D-F07 scopes repair to answer JSON validity), so a
claim without a validated verdict can never display as supported.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "VERDICTS",
    "VERIFY_RESULTS_SCHEMA",
    "VerifierSchemaError",
    "VerifyVerdict",
    "parse_verify_output",
]

VERDICTS = ("supported", "partial", "unsupported")

# Documentation/traceability mirror of the enforced contract (the endpoint has
# no response_format; persistence records may embed this for audit).
VERIFY_RESULTS_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["results"],
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["claim_index", "verdict", "reason"],
                "properties": {
                    "claim_index": {"type": "integer"},
                    "verdict": {"enum": list(VERDICTS)},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}

_ENTRY_KEYS = {"claim_index", "verdict", "reason"}


class VerifierSchemaError(ValueError):
    """Verifier output violates the exact FR-VER-3 contract."""


@dataclass(frozen=True)
class VerifyVerdict:
    """One validated entailment verdict for one claim."""

    claim_index: int
    verdict: str
    reason: str


def parse_verify_output(content: str | None, *, expected_indices: Sequence[int]) -> list[VerifyVerdict]:
    """Strictly parse + validate one verifier output against the sent claims.

    ``expected_indices`` is the claim_index space that was sent (the T03
    claim indices, which may be a subset of 0..n-1 when quote-stage failures
    are excluded). Raises ``VerifierSchemaError`` with every violation joined
    into one message; model-provided content is inert data.
    """
    errors: list[str] = []
    if content is None:
        raise VerifierSchemaError("verifier output carried no content string")
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        raise VerifierSchemaError(f"invalid JSON in verifier output: {exc}") from exc

    if not isinstance(parsed, dict):
        raise VerifierSchemaError("verifier payload must be a JSON object")
    missing = {"results"} - set(parsed)
    extra = set(parsed) - {"results"}
    if missing:
        errors.append(f"missing top-level keys {sorted(missing)}")
    if extra:
        errors.append(f"unknown top-level keys {sorted(extra)}")
    if missing or extra:
        raise VerifierSchemaError("; ".join(errors))

    results = parsed["results"]
    if not isinstance(results, list):
        raise VerifierSchemaError("results must be a list")

    expected = set(expected_indices)
    seen: dict[int, VerifyVerdict] = {}
    for pos, entry in enumerate(results):
        where = f"results[{pos}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: entry must be an object")
            continue
        entry_missing = _ENTRY_KEYS - set(entry)
        entry_extra = set(entry) - _ENTRY_KEYS
        if entry_missing:
            errors.append(f"{where}: missing keys {sorted(entry_missing)}")
        if entry_extra:
            errors.append(f"{where}: unknown keys {sorted(entry_extra)}")
        if entry_missing or entry_extra:
            continue

        claim_index = entry["claim_index"]
        if isinstance(claim_index, bool) or not isinstance(claim_index, int):
            errors.append(f"{where}: claim_index must be an integer, got {claim_index!r}")
            continue
        if claim_index not in expected:
            errors.append(f"{where}: claim_index {claim_index} was not sent for verification")
            continue
        if claim_index in seen:
            errors.append(f"{where}: duplicate claim_index {claim_index}")
            continue

        verdict = entry["verdict"]
        if verdict not in VERDICTS:
            errors.append(f"{where}: verdict {verdict!r} is not one of {list(VERDICTS)}")
            continue

        reason = entry["reason"]
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{where}: reason must be a non-empty string")
            continue
        if "\n" in reason or "\r" in reason:
            errors.append(f"{where}: reason must be a single line")
            continue

        seen[claim_index] = VerifyVerdict(claim_index=claim_index, verdict=verdict, reason=reason.strip())

    omitted = sorted(expected - set(seen))
    if omitted:
        errors.append(f"omitted claim indices {omitted} (one-to-one coverage required)")

    if errors:
        raise VerifierSchemaError("; ".join(errors))
    return [seen[index] for index in sorted(seen)]
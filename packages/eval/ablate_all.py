"""P5-T05 ablation driver: all four baseline ablations, evaluation-only.

TASKS.md P5-T05 runs four comparisons against the same frozen gold set:

1. **no rerank** and 2. **no hybrid** — stage toggles on the frozen retrieval
   stack, already covered by :mod:`packages.eval.ablate_retrieval`
   (CONFIGS: ``no_rerank`` / ``no_hybrid_dense`` / ``no_hybrid_lexical``);
   this module names them for the registry/CSV and the driver reuses the
   existing harness with local embed/rerank (zero hosted quota).
3. **single vs double parse** — ingestion-level ablation: re-ingest the gold
   corpus with ``parse_mode: single`` into a SEPARATE collection (never touch
   the production collection) and re-run the retrieval grid against it.
4. **verifier off** — strictly isolated evaluation mode implemented here:
   :func:`verifier_off_decision` fabricates an entailment verdict marking
   every claim ``supported`` with zero gateway calls, so the removal policy
   never fires and the measured delta isolates what the verifier earns.

**Isolation contract (P5-T05 / D-F08).** The verifier stays mandatory in
production: there is no runtime toggle, no config flag, and no production
code path imports this module. ``verifier_off`` exists only inside the eval
driver, applies only through :func:`verifier_off_patched` (which patches
``apps.api.services.regenerate.verify_entailment`` for the duration of one
``with`` block and restores the original on exit), and every artifact it
produces is labelled ``verifier_off`` — its unverified answers are never
displayable and never written to production conversation tables.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from apps.api.schemas.answer import AnswerPayload
from apps.api.verifier.entailment import ClaimEntailment, EntailmentDecision
from apps.api.verifier.structural import enumerate_claims

# The four P5-T05 ablation comparisons (registry order = TASKS.md order).
ABLATION_NAMES = ("no_rerank", "no_hybrid", "single_parse", "verifier_off")

# Retrieval ablations reuse the P3-T08 stage toggles (D-F11 configs).
RETRIEVAL_ABLATION_CONFIGS = ("no_rerank", "no_hybrid_dense", "no_hybrid_lexical")

VERIFIER_OFF_MODEL = "verifier-off-eval"

# Default CSV columns for the P5 comparison matrix; the driver may pass a
# wider column set (citation/latency/slice metrics) with the same builder.
CSV_COLUMNS = ("recall_at_k", "mrr", "correctness")


def verifier_off_decision(payload: AnswerPayload) -> EntailmentDecision:
    """Fabricate the verifier-off entailment verdict for one answer payload.

    Every enumerated claim becomes ``supported`` (stage ``entailment``,
    ``quote_ok`` true, no verdict-level caveat) so
    :func:`apps.api.verifier.policy.apply_removal_policy` removes nothing and
    badges nothing. Zero gateway calls are implied: the stub never touches a
    gateway, a prompt, or the network. The record is labelled so no artifact
    can masquerade as a real verification run.
    """
    entailments = tuple(
        ClaimEntailment(
            claim_index=index,
            stage="entailment",
            quote_ok=True,
            quote_reason=None,
            verdict="supported",
            reason="verifier_off evaluation stub (P5-T05): no entailment check performed",
            status="supported",
        )
        for index, _sentence in enumerate_claims(payload)
    )
    return EntailmentDecision(
        status="ok",
        entailments=entailments,
        gateway_calls=0,
        model=VERIFIER_OFF_MODEL,
        prompt_version="none",
        fallback=None,
        record={
            "verifier_off": True,
            "mode": "eval-only",
            "schema_version": 1,
            "task": "P5-T05",
            "status": "ok",
            "model": VERIFIER_OFF_MODEL,
            "gateway_calls": 0,
            # Same per-claim schema the production verifier record carries
            # (apps.api.verifier.entailment._build_record): chat_orchestrator's
            # _verdict_statuses consumes records[-1]["claims"] as dicts.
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
            "note": "P5-T05 verifier-off ablation; not a production verification",
        },
    )


def _stub_verify_entailment(payload: AnswerPayload, **kwargs: Any) -> EntailmentDecision:
    """Drop-in replacement for ``verify_entailment`` under the patch context."""
    return verifier_off_decision(payload)


@contextmanager
def verifier_off_patched() -> Iterator[None]:
    """Temporarily swap the pipeline's verify stage for the eval-only stub.

    Patches ``apps.api.services.regenerate.verify_entailment`` (the single
    call site of the verify stage in the answer pipeline) for the duration of
    the block and restores the original on exit — including on failure. The
    production module is never edited; the swap lives and dies with this
    context manager inside the eval driver.
    """
    import apps.api.services.regenerate as regenerate

    original = regenerate.verify_entailment
    regenerate.verify_entailment = _stub_verify_entailment
    try:
        yield
    finally:
        regenerate.verify_entailment = original


def _cell(value: Any) -> str:
    return "" if value is None else str(value)


def metrics_csv_rows(
    results: Mapping[str, Mapping[str, Any]],
    *,
    columns: tuple[str, ...] = CSV_COLUMNS,
) -> str:
    """Render the comparison matrix as CSV text (header + one row per ablation).

    Missing metrics render as empty cells — a failed or partial ablation is
    never silently dropped (TASKS.md P5-T05: report, do not hide).
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["ablation", *columns])
    for name, metrics in results.items():
        writer.writerow([name, *(_cell(metrics.get(column)) for column in columns)])
    return buffer.getvalue()


__all__ = [
    "ABLATION_NAMES",
    "CSV_COLUMNS",
    "RETRIEVAL_ABLATION_CONFIGS",
    "VERIFIER_OFF_MODEL",
    "metrics_csv_rows",
    "verifier_off_decision",
    "verifier_off_patched",
]
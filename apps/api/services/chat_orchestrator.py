"""P4-T07: SSE chat orchestration (PRD §7.7 FR-UI-2, §8–9, §12; D-F08/09/10).

``stream_chat`` drives one chat turn end to end and yields the event dicts
the router renders as SSE frames:

- status events ``rewriting → retrieving → reranking → answering →
  verifying`` (reranking only when fusion produced candidates);
- exactly one terminal event, always last: ``answer`` — emitted only after
  the removal/badge/refusal policy AND citation resolution passed — or
  ``refusal``/``failure``, which never carry answer text.

No answer tokens ever stream and nothing unverified displays: the answer
event carries only the display-safe payload (summary, paragraphs with
badges, resolved citation chips). Confidential collections refuse before
any processing or hosted call (privacy policy, D-F10) and persist nothing.

Persistence (PRD §8 audit columns): the user row (original question +
rewritten standalone query) is written after the rewrite stage so it
survives a mid-pipeline disconnect; the assistant row is written at the
terminal event with ``answer_json``/``verifier_json``/``trace_json``. A
disconnect persists an honest ``disconnected`` trace with empty content.
The trace carries the trace id, model IDs, per-stage latency, per-role call
counts, retrieved chunk ids/scores, abstention decision, and citations —
redacted of secrets before it is stored or streamed.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from apps.api.config import Settings
from apps.api.db.repository import Repository
from apps.api.model_config import load_retrieval
from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
from apps.api.observability import redact
from apps.api.privacy import PrivacyPolicyError, load_privacy_policy
from apps.api.schemas.citations import CitationResolutionOut
from apps.api.schemas.events import ChatRequest
from apps.api.services.abstention import evaluate_abstention
from apps.api.services.context import SourceChunk, assemble_context
from apps.api.services.regenerate import PipelineDecision, iter_pipeline_events
from apps.api.services.retrieval import RetrievalError
from apps.api.services.retrieval.rerank import build_query_trace, rerank_candidates
from apps.api.services.retrieval.rrf import rrf_fuse
from apps.api.services.retrieval.service import DEFAULT_QDRANT_COLLECTION, retrieve
from apps.api.services.rewrite import rewrite_question
from apps.api.verifier.citations import ChunkBlock, ChunkSource, CitationClaim, resolve_citations

__all__ = [
    "ChatServices",
    "default_chat_services",
    "stream_chat",
]

_TRACE_ROLES = ("rewrite", "embed", "rerank", "answer", "verify")

_NO_GROUNDING_REFUSAL = (
    "I could not find content in this collection that supports an answer "
    "to that question."
)
_BELOW_THRESHOLD_REFUSAL = (
    "Retrieval confidence for that question is below the calibrated "
    "abstention threshold; I will not answer without grounding."
)
_ABSTENTION_REFUSALS = {
    "no_candidates": _NO_GROUNDING_REFUSAL,
    "below_threshold": _BELOW_THRESHOLD_REFUSAL,
    "invalid_score": _BELOW_THRESHOLD_REFUSAL,
    "gate_disabled_uninitialized": _NO_GROUNDING_REFUSAL,
}

# Sentinel: "use the frozen config threshold" (NULL in config = gate
# disabled until calibrated, D-P5-01); tests may override explicitly.
_UNSET = object()


@dataclass(frozen=True)
class ChatServices:
    """Injected services for the chat route.

    ``gateway`` is the ``HostedCallGateway`` (D-F10 sole hosted path); the
    repositories are the production psycopg implementations or test fakes.
    ``secrets`` are redacted from every persisted trace/record.
    """

    gateway: Any
    vector_store: Any
    lexical_repo: Any
    scope_repo: Any
    chunk_repo: Any
    secrets: tuple[str, ...] = ()
    collection_name: str = DEFAULT_QDRANT_COLLECTION


class _CountingGateway:
    """Transparent gateway proxy counting calls per role for the trace."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.counts: dict[str, int] = {}

    def call(self, role: str, body: Any) -> Any:
        self.counts[role] = self.counts.get(role, 0) + 1
        return self._inner.call(role, body)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 3)


def _label_sort_key(label: str) -> tuple[int, str]:
    tail = label[1:]
    return (int(tail) if tail.isdigit() else 0, label)


def default_chat_services(
    settings: Settings,
    *,
    hosted_expected_reason: str | None = None,
) -> ChatServices:
    """Production wiring (lazy imports; tests inject fakes instead).

    Reads ``DATABASE_URL`` from the environment like ``create_app_from_env``;
    Qdrant base URL from ``CITERAG_QDRANT_URL`` (default localhost:6333).

    ``hosted_expected_reason`` pins the ``CITERAG_LIVE_CALL_REASON`` the hosted
    sender will accept; it defaults to the P0-T04 transport reason. Eval drivers
    that label their live procedure differently (e.g. P5-T05) must pass it here,
    or every hosted send is rejected by ``assert_live_reason`` before the network.
    """
    import os

    from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION
    from apps.api.nim_gateway.local_embed import EmbedRoutingGateway, LocalEmbedGateway
    from apps.api.nim_gateway.local_rerank import LocalRerankGateway
    from apps.api.nim_gateway.resilience import HostedCallGateway
    from apps.api.nim_gateway.transport import LIVE_REASON, HttpxSender
    from apps.api.repositories.chunks import PsycopgChunkRepository
    from apps.api.repositories.vector_store import QdrantStore
    from apps.api.services.retrieval.lexical import PsycopgLexicalRepository
    from apps.api.services.retrieval.service import PsycopgDocumentScopeRepository

    dsn = os.environ.get("DATABASE_URL", "")
    if not dsn:
        raise RuntimeError("DATABASE_URL is required to build production chat services")
    secrets = (settings.nim_api_key,) if settings.nim_api_key else ()
    # Embed and rerank route to the local NVFP4 vLLM endpoints (both hosted
    # endpoints withdrawn, DECISION.md D-P4-04/D-P4-05); every other role
    # (rewrite, verify, answer) stays hosted.
    sender_reason = LIVE_REASON if hosted_expected_reason is None else hosted_expected_reason
    gateway = EmbedRoutingGateway(
        hosted=HostedCallGateway(
            HttpxSender(settings, expected_reason=sender_reason),
            secrets=secrets,
        ),
        local_embed=LocalEmbedGateway(),
        local_rerank=LocalRerankGateway(),
    )
    return ChatServices(
        gateway=gateway,
        vector_store=QdrantStore(
            os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333"),
            dimension=NATIVE_EMBED_DIMENSION,
        ),
        lexical_repo=PsycopgLexicalRepository(dsn),
        scope_repo=PsycopgDocumentScopeRepository(dsn),
        chunk_repo=PsycopgChunkRepository(dsn),
        secrets=secrets,
    )


def _verdict_statuses(records: tuple[dict[str, Any], ...]) -> dict[int, str]:
    """Per-claim verdicts from the LAST verifier round (what displays)."""
    if not records:
        return {}
    last = records[-1] or {}
    statuses: dict[int, str] = {}
    for claim in last.get("claims", []):
        verdict = claim.get("verdict")
        if verdict:
            statuses[int(claim["claim_index"])] = str(verdict)
    return statuses


def _paragraph_payload(display: Any) -> list[list[dict[str, Any]]]:
    return [
        [
            {
                "text": s.text,
                "type": s.type,
                "badge": s.badge,
                "chunk_ids": list(s.chunk_ids),
                "quote": s.quote,
                "claim_index": s.claim_index,
            }
            for s in paragraph
        ]
        for paragraph in display.paragraphs
    ]


def _resolve_display_citations(
    display: Any,
    context_chunks: Any,
    stored_by_key: dict[tuple[int, str], Any],
    chunk_repo: Any,
    statuses: dict[int, str],
) -> list[dict[str, Any]]:
    """Resolve every surviving claim's chips (P4-T06) into UI payloads.

    Claims cite context labels (C1…); each cited chunk contributes one
    ``ChunkSource`` keyed by its label, with block provenance from the
    repository. A chunk with no stored blocks degrades honestly to
    ``all_chunk_blocks`` — never a guessed highlight.
    """
    claims = []
    for paragraph in display.paragraphs:
        for sentence in paragraph:
            if sentence.type == "claim" and sentence.claim_index is not None:
                claims.append(CitationClaim(
                    claim_index=sentence.claim_index,
                    quote=sentence.quote or "",
                    chunk_ids=tuple(sentence.chunk_ids),
                    verdict=statuses.get(sentence.claim_index, "supported"),
                ))
    if not claims:
        return []

    by_label = {chunk.label: chunk for chunk in context_chunks if chunk.label}
    cited: set[str] = set()
    for claim in claims:
        cited.update(claim.chunk_ids)

    sources = []
    for label in sorted(cited, key=_label_sort_key):
        context_chunk = by_label.get(label)
        if context_chunk is None:
            continue  # unknown label: resolution reports chunk_unavailable
        stored = stored_by_key.get((context_chunk.document_id, context_chunk.chunk_id))
        rows = chunk_repo.list_chunk_blocks(
            document_id=context_chunk.document_id,
            chunk_ids=[context_chunk.chunk_id],
        )
        blocks = tuple(
            ChunkBlock(
                block_id=row[1], page_no=row[2], order_idx=row[3], class_=row[4],
                text=row[5], html=row[6], bbox_norm=row[7], bbox_px=row[8],
                bbox_pdf=row[9],
            )
            for row in rows
        )
        continues_from = context_chunk.continues_from_chunk_id
        if continues_from:
            for other in context_chunks:
                if other.chunk_id == continues_from and other.label:
                    continues_from = other.label
                    break
        sources.append(ChunkSource(
            chunk_id=label,
            document_id=context_chunk.document_id,
            page_start=context_chunk.page_start,
            page_end=context_chunk.page_end,
            continues_from=continues_from,
            html=stored.html if stored is not None else None,
            blocks=blocks,
        ))

    resolutions = resolve_citations(claims, sources)
    return [
        CitationResolutionOut.model_validate(resolution).model_dump(by_alias=True)
        for resolution in resolutions
    ]


def stream_chat(
    *,
    settings: Settings,
    repo: Repository,
    services: ChatServices,
    body: ChatRequest,
    collection: Any,
    trace_id: str | None = None,
    abstention_threshold: Any = _UNSET,
    abstention_threshold_version: Any = _UNSET,
    clock: Any = None,
) -> Iterator[dict[str, Any]]:
    """Yield ``{"event": name, "data": {...}}`` frames for one chat turn.

    The router serialises each frame with ``sse_format``. Exactly one
    terminal event is yielded, always last; ``answer`` carries the complete
    display-safe payload only after policies and citation resolution pass.
    """
    trace_id = trace_id or uuid.uuid4().hex
    clock = clock or (lambda: datetime.now(UTC))
    started = time.perf_counter()
    latency: dict[str, float] = {}
    gateway = _CountingGateway(services.gateway)
    user_persisted = False
    terminal_persisted = False

    trace: dict[str, Any] = {
        "schema_version": 1,
        "task": "P4-T07",
        "trace_id": trace_id,
        "collection_id": collection.id,
        "conversation_id": body.conversation_id,
        "doc_ids_requested": list(body.doc_ids) if body.doc_ids else None,
        "doc_ids_effective": None,
        "outcome": "failure",
        "models": {
            "rewrite": None,
            "embed": LOCAL_EMBED_MODEL,
            "rerank": None,
            "answer": EXPECTED_MODELS["answer"],
            "verify": EXPECTED_MODELS["verify"],
        },
        "gateway_calls": {role: 0 for role in _TRACE_ROLES},
        "latency_ms": {},
        "rewrite": None,
        "query_trace": None,
        "retrieved": [],
        "abstention": None,
        "context": None,
        "pipeline": None,
        "citations": [],
        "created_at": clock().isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    }

    def finalize() -> dict[str, Any]:
        latency["total"] = _ms(started)
        trace["latency_ms"] = dict(latency)
        trace["gateway_calls"] = {
            **{role: gateway.counts.get(role, 0) for role in _TRACE_ROLES},
            "total": sum(gateway.counts.values()),
        }
        return redact(trace, secrets=services.secrets)

    try:
        # Confidential gate: refuse before ANY processing or hosted call
        # (privacy policy / D-F10). Nothing is persisted for this turn.
        try:
            load_privacy_policy().assert_hosted_allowed(
                confidential=bool(collection.confidential)
            )
        except PrivacyPolicyError as exc:
            trace["outcome"] = "refusal"
            trace["refusal_reason"] = str(exc)
            finalize()
            yield {
                "event": "refusal",
                "data": {"trace_id": trace_id, "reason": str(exc), "message_id": None},
            }
            return

        # -- stage: rewriting (P3-T01 conditional rewrite) -------------------
        stage_started = time.perf_counter()
        yield {"event": "rewriting", "data": {"trace_id": trace_id, "stage": "rewriting"}}
        # Rewrite-history hygiene (incident 2027-01-01): only grounded
        # assistant answers may enter the rewrite context. Refusal/failure
        # boilerplate persisted as assistant rows is system text, not
        # conversation — feeding it to the rewriter let the model echo the
        # boilerplate back as the "standalone query" and poison retrieval
        # on every subsequent turn.
        history = [
            {"role": message.role, "content": message.content}
            for message in repo.list_messages(conversation_id=body.conversation_id)
            if message.role != "assistant"
            or (
                isinstance(message.trace_json, dict)
                and message.trace_json.get("outcome") == "answer"
            )
        ]
        rewrite = rewrite_question(body.question, history, gateway=gateway)
        latency["rewriting"] = _ms(stage_started)
        standalone = rewrite.standalone_query or body.question
        trace["models"]["rewrite"] = rewrite.model
        trace["rewrite"] = {
            "performed": rewrite.performed,
            "status": rewrite.status,
            "trigger": rewrite.trigger,
            "original_question": body.question,
            "standalone_query": standalone if rewrite.performed else body.question,
            "model": rewrite.model,
            "prompt_version": rewrite.prompt_version,
            "latency_ms": rewrite.latency_ms,
            "gateway_calls": rewrite.gateway_calls,
        }
        # User row survives a mid-pipeline disconnect (PRD §8 audit).
        repo.add_message(
            conversation_id=body.conversation_id,
            role="user",
            content=body.question,
            rewritten_query=standalone if rewrite.performed else None,
        )
        user_persisted = True

        # -- stage: retrieving (P3-T02 scoped dense + lexical) ---------------
        stage_started = time.perf_counter()
        yield {"event": "retrieving", "data": {"trace_id": trace_id, "stage": "retrieving"}}
        retrieval = retrieve(
            query=standalone,
            collection_id=body.collection_id,
            doc_ids=body.doc_ids,
            gateway=gateway,
            vector_store=services.vector_store,
            lexical_repo=services.lexical_repo,
            scope_repo=services.scope_repo,
            collection_name=services.collection_name,
        )
        latency["retrieving"] = _ms(stage_started)
        trace["doc_ids_effective"] = list(retrieval.trace.get("doc_ids") or []) or None
        fused = rrf_fuse(retrieval.dense, retrieval.lexical)

        # -- stage: reranking (only for grounded fusion candidates) ----------
        outcome = None
        stored_by_key: dict[tuple[int, str], Any] = {}
        if fused:
            for document_id in sorted({candidate.document_id for candidate in fused}):
                for stored in services.chunk_repo.list_chunks(document_id=document_id):
                    stored_by_key[(stored.document_id, stored.chunk_id)] = stored
            # Ground every candidate before reranking: a vector-store point whose
            # chunk_id no longer exists in PostgreSQL (stale index leftover) has
            # no text to score, and the rerank contract rejects empty passages
            # (min_length=1 -> HTTP 400). Ungrounded candidates are dropped
            # instead of sent blank; the trace keeps fused_count versus
            # rerank_input_count so the drop stays visible.
            grounded = []
            texts = []
            for candidate in fused:
                stored = stored_by_key.get((candidate.document_id, candidate.chunk_id))
                if stored is not None and stored.text.strip():
                    grounded.append(candidate)
                    texts.append(stored.text)
            if grounded:
                stage_started = time.perf_counter()
                yield {"event": "reranking", "data": {"trace_id": trace_id, "stage": "reranking"}}
                outcome = rerank_candidates(
                    standalone, gateway=gateway, fused=grounded, texts=texts
                )
                latency["reranking"] = _ms(stage_started)
                trace["models"]["rerank"] = outcome.model
                trace["query_trace"] = build_query_trace(retrieval, fused, outcome)
            else:
                trace["query_trace"] = dict(retrieval.trace)
        else:
            trace["query_trace"] = dict(retrieval.trace)

        # -- abstention gate (P3-T05; NULL threshold = gate disabled) --------
        # Threshold + version pin travel together from frozen config (P5-T03,
        # D-P5-01); explicit overrides exist for tests/draft runs only.
        frozen_retrieval = load_retrieval()
        threshold = (
            frozen_retrieval.abstention_threshold
            if abstention_threshold is _UNSET
            else abstention_threshold
        )
        threshold_version = (
            frozen_retrieval.abstention_threshold_version
            if abstention_threshold_version is _UNSET
            else abstention_threshold_version
        )
        ranked = list(outcome.candidates) if outcome is not None else []
        trace["retrieved"] = [
            {
                "chunk_id": candidate.chunk_id,
                "document_id": candidate.document_id,
                "rerank_rank": candidate.rerank_rank,
                "rerank_score": candidate.rerank_score,
                "dense_rank": candidate.dense_rank,
                "dense_score": candidate.dense_score,
                "lexical_rank": candidate.lexical_rank,
                "lexical_score": candidate.lexical_score,
                "page_start": candidate.page_start,
                "page_end": candidate.page_end,
            }
            for candidate in ranked
        ]
        decision = evaluate_abstention(
            ranked, threshold=threshold, threshold_version=threshold_version
        )
        trace["abstention"] = decision.to_dict()
        if not decision.answerable:
            reason = _ABSTENTION_REFUSALS.get(
                decision.reason,
                "The retrieved context is not confident enough to answer "
                "that question; refusing without grounding.",
            )
            trace["outcome"] = "refusal"
            trace["refusal_reason"] = reason
            final_trace = finalize()
            message = repo.add_message(
                conversation_id=body.conversation_id,
                role="assistant",
                content=reason,
                answer_json=None,
                verifier_json=[],
                trace_json=final_trace,
            )
            terminal_persisted = True
            yield {
                "event": "refusal",
                "data": {
                    "trace_id": trace_id,
                    "reason": reason,
                    "message_id": message.id,
                },
            }
            return

        # -- context assembly (P3-T04 labels + neighbors) --------------------
        sources: dict[tuple[int, str], SourceChunk] = {}
        by_row_id: dict[int, SourceChunk] = {}
        for candidate in ranked:
            stored = stored_by_key.get((candidate.document_id, candidate.chunk_id))
            if stored is None:
                continue  # assemble_context excludes chunks without source
            source = SourceChunk(
                row_id=stored.id,
                document_id=stored.document_id,
                collection_id=candidate.collection_id,
                chunk_id=stored.chunk_id,
                text=stored.text,
                token_count=stored.token_count,
                continues_from_row_id=stored.continues_from,
                page_start=stored.page_start,
                page_end=stored.page_end,
                section_path=stored.section_path,
                chunk_type=stored.chunk_type,
            )
            sources[(source.document_id, source.chunk_id)] = source
            by_row_id[source.row_id] = source
        assembled = assemble_context(ranked, sources=sources, by_row_id=by_row_id)
        trace["context"] = {
            "budget_tokens": assembled.budget_tokens,
            "used_tokens": assembled.used_tokens,
            "chunks": len(assembled.chunks),
            # P4-T08: label -> stored chunk id, so recorded citation chips
            # (which cite C1..Cn labels) resolve to exact gold identities.
            "labels": dict(assembled.trace.get("labels") or {}),
        }

        # -- stages: answering + verifying (P4-T02..T05 pipeline) ------------
        pipeline = iter_pipeline_events(
            body.question,
            assembled.chunks,
            gateway=gateway,
            secrets=services.secrets,
            clock=clock,
        )
        pipeline_decision: PipelineDecision | None = None
        current_stage: str | None = None
        stage_started = time.perf_counter()
        while True:
            try:
                event = next(pipeline)
            except StopIteration as stop:
                pipeline_decision = stop.value
                break
            if current_stage is not None:
                latency[current_stage] = latency.get(current_stage, 0.0) + _ms(stage_started)
            current_stage = event["stage"]
            stage_started = time.perf_counter()
            yield {
                "event": event["stage"],
                "data": {
                    "trace_id": trace_id,
                    "stage": event["stage"],
                    "attempt": event["attempt"],
                },
            }
        if current_stage is not None:
            latency[current_stage] = latency.get(current_stage, 0.0) + _ms(stage_started)
        assert pipeline_decision is not None

        decision = pipeline_decision
        if decision.outcome == "answer":
            display = decision.display
            statuses = _verdict_statuses(decision.verifier_records)
            citations = _resolve_display_citations(
                display, assembled.chunks, stored_by_key, services.chunk_repo, statuses
            )
            paragraphs = _paragraph_payload(display)
            summary = display.summary
            content = "\n\n".join(
                " ".join(sentence["text"] for sentence in paragraph)
                for paragraph in paragraphs
            )
            if decision.verifier_records:
                last_record = decision.verifier_records[-1] or {}
                if last_record.get("model"):
                    trace["models"]["verify"] = last_record["model"]
            trace["outcome"] = "answer"
            trace["pipeline"] = {
                **decision.audit,
                "gateway_calls": decision.gateway_calls,
            }
            trace["citations"] = citations
            final_trace = finalize()
            message = repo.add_message(
                conversation_id=body.conversation_id,
                role="assistant",
                content=content,
                answer_json={
                    "outcome": "answer",
                    "summary": summary,
                    "paragraphs": paragraphs,
                    "citations": citations,
                },
                verifier_json=list(decision.verifier_records),
                trace_json=final_trace,
            )
            terminal_persisted = True
            yield {
                "event": "answer",
                "data": {
                    "trace_id": trace_id,
                    "message_id": message.id,
                    "summary": summary,
                    "paragraphs": paragraphs,
                    "citations": citations,
                },
            }
            return

        if decision.outcome == "refusal":
            reason = decision.refusal_reason or (
                "The verified context does not support a grounded answer."
            )
            if decision.verifier_records:
                last_record = decision.verifier_records[-1] or {}
                if last_record.get("model"):
                    trace["models"]["verify"] = last_record["model"]
            trace["outcome"] = "refusal"
            trace["refusal_reason"] = reason
            trace["pipeline"] = {
                **decision.audit,
                "gateway_calls": decision.gateway_calls,
            }
            final_trace = finalize()
            message = repo.add_message(
                conversation_id=body.conversation_id,
                role="assistant",
                content=reason,
                answer_json=None,
                verifier_json=list(decision.verifier_records),
                trace_json=final_trace,
            )
            terminal_persisted = True
            yield {
                "event": "refusal",
                "data": {
                    "trace_id": trace_id,
                    "reason": reason,
                    "message_id": message.id,
                },
            }
            return

        # decision.outcome == "failure": honest failure, no answer text
        error = decision.error or "pipeline_failure"
        trace["outcome"] = "failure"
        trace["error"] = error
        trace["pipeline"] = {
            **decision.audit,
            "gateway_calls": decision.gateway_calls,
        }
        final_trace = finalize()
        message = repo.add_message(
            conversation_id=body.conversation_id,
            role="assistant",
            content="",  # messages.content is NOT NULL: "" = nothing displayed
            answer_json=None,
            verifier_json=list(decision.verifier_records),
            trace_json=final_trace,
        )
        terminal_persisted = True
        yield {
            "event": "failure",
            "data": {"trace_id": trace_id, "error": error, "message_id": message.id},
        }
        return

    except RetrievalError as exc:
        error = f"retrieval_error: {exc}"
        trace["outcome"] = "failure"
        trace["error"] = error
        final_trace = finalize()
        if user_persisted and not terminal_persisted:
            message = repo.add_message(
                conversation_id=body.conversation_id,
                role="assistant",
                content="",
                answer_json=None,
                verifier_json=[],
                trace_json=final_trace,
            )
            terminal_persisted = True
            message_id: int | None = message.id
        else:
            message_id = None
        yield {
            "event": "failure",
            "data": {"trace_id": trace_id, "error": error, "message_id": message_id},
        }
    except Exception as exc:  # honest orchestration failure; never leaks text
        error = f"orchestration_error: {type(exc).__name__}"
        trace["outcome"] = "failure"
        trace["error"] = error
        final_trace = finalize()
        message_id = None
        if user_persisted and not terminal_persisted:
            try:
                message = repo.add_message(
                    conversation_id=body.conversation_id,
                    role="assistant",
                    content="",
                    answer_json=None,
                    verifier_json=[],
                    trace_json=final_trace,
                )
                terminal_persisted = True
                message_id = message.id
            except Exception:
                pass
        yield {
            "event": "failure",
            "data": {"trace_id": trace_id, "error": error, "message_id": message_id},
        }
    finally:
        # Client disconnect (GeneratorExit) or any path that ended without a
        # terminal event: persist the honest outcome, never an answer.
        if user_persisted and not terminal_persisted:
            try:
                trace["outcome"] = "disconnected"
                final_trace = finalize()
                repo.add_message(
                    conversation_id=body.conversation_id,
                    role="assistant",
                    content="",
                    answer_json=None,
                    verifier_json=[],
                    trace_json=final_trace,
                )
            except Exception:
                pass
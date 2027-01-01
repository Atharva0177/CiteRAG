"""P4-T07: POST /chat SSE orchestration — event contract, honesty, traces.

PRD §7.7 FR-UI-2 / §8–9 / §12, decisions D-F08/D-F09/D-F10:

- the stream emits status events (rewriting, retrieving, reranking,
  answering, verifying) and exactly one terminal event, always last:
  ``answer`` (only after every policy + citation resolution passed),
  ``refusal`` (no answer text), or ``failure`` (no answer text);
- no answer tokens ever stream; nothing unverified displays;
- confidential collections refuse before any processing or hosted call
  (D-F10 / privacy policy) and persist nothing;
- every turn persists the user message (original question + rewritten
  query) and the assistant message (answer/verifier/trace JSON); the trace
  carries trace id, model IDs, per-stage latency, call counts, retrieved
  chunk ids/scores, and is redacted;
- a mid-stream disconnect persists an honest ``disconnected`` outcome;
- scope/ownership violations are 404 (never 403), malformed bodies 422.

Offline by construction: every hosted call goes through the scripted
gateway fake, and conftest blocks the network, so no quota is spent.
"""

from __future__ import annotations

import json
import socket
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.db.models import (
    Collection,
    Conversation,
    Document,
    Message,
    StoredChunk,
)
from apps.api.main import create_app
from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
from apps.api.nim_gateway.resilience import CallResult
from apps.api.repositories.vector_store import SearchHit, VectorPayload
from apps.api.schemas.events import ChatRequest
from apps.api.services.chat_orchestrator import ChatServices, stream_chat
from apps.api.services.retrieval import lexical as lexical_mod

SETTINGS = Settings(
    environment="test",
    fixtures_only=True,
    development_user_id="dev-local",
    log_level="INFO",
    upload_max_bytes=1_000_000,
)

TRACE_ID = "trace-t07-test"
QUESTION = "How many sensor channels does the Atlas hub support?"
STANDALONE = "What does the Atlas Sensor Hub do?"
TEXT_A = "The Atlas Sensor Hub supports up to 32 registered sensor channels."
CHUNK_ID = "chunk-a"
DOC_ID = 10
COLLECTION_ID = 1
EMBED_VECTOR = [0.25, -0.5, 0.75, 0.125]
BBOX_NORM = [[0.1, 0.2, 0.6, 0.35]]
BBOX_PX = [[10.0, 20.0, 60.0, 35.0]]
BBOX_PDF = [[10.5, 20.5, 60.5, 35.5]]

# Captured before conftest patches them (same reason as
# tests/test_citation_resolution.py): the ASGI TestClient needs loopback
# sockets for its event-loop self-pipe on Windows. No hosted call can use
# them — every gateway call goes through the scripted fake.
_REAL = (socket.create_connection, socket.socket.connect, socket.socket.connect_ex)


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


# ---------------------------------------------------------------------------
# Offline doubles
# ---------------------------------------------------------------------------


class RoleGateway:
    """Scripted per-role gateway; raises on any call beyond the budget."""

    def __init__(self, scripts: dict[str, list[CallResult]]) -> None:
        self._scripts = {role: list(results) for role, results in scripts.items()}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, role: str, body: dict[str, Any]) -> CallResult:
        script = self._scripts.get(role)
        if not script:
            raise AssertionError(
                f"unexpected gateway call beyond scripted budget (role {role!r})"
            )
        self.calls.append((role, body))
        return script.pop(0)

    def roles(self) -> list[str]:
        return [role for role, _ in self.calls]

    def count(self, role: str) -> int:
        return sum(1 for r, _ in self.calls if r == role)


def call_result(
    body: Any,
    *,
    ok: bool = True,
    status_code: int = 200,
    error: dict | None = None,
) -> CallResult:
    return CallResult(
        ok=ok,
        status_code=status_code if ok else 503,
        body=body,
        attempts=1,
        cache_hit=False,
        latency_ms=5.0,
        error=error,
        fallback=None,
    )


def chat_result(content: str | None) -> CallResult:
    body = (
        {"choices": [{"message": {"content": content}}]}
        if content is not None
        else {"choices": []}
    )
    return call_result(body)


def embed_result() -> CallResult:
    return call_result(
        {"model": LOCAL_EMBED_MODEL, "data": [{"index": 0, "embedding": list(EMBED_VECTOR)}]}
    )


def rerank_result(logit: float) -> CallResult:
    return call_result({"rankings": [{"index": 0, "logit": logit}]})


def happy_gateway(**overrides: list[CallResult]) -> RoleGateway:
    scripts = {
        "embed": [embed_result()],
        "rerank": [rerank_result(0.9)],
        "answer": [chat_result(answer_text())],
        "verify": [chat_result(verify_text(1))],
    }
    scripts.update(overrides)
    return RoleGateway(scripts)


def answer_text(
    *,
    n_claims: int = 1,
    summary: str | None = None,
) -> str:
    sentences = [
        {
            "text": f"Claim {i}: the hub supports 32 channels."
            if n_claims > 1
            else "The hub supports 32 channels.",
            "type": "claim",
            "chunk_ids": ["C1"],
            "quote": TEXT_A,
        }
        for i in range(n_claims)
    ]
    return json.dumps(
        {
            "abstain": False,
            "abstain_reason": None,
            "summary": summary or " ".join(s["text"] for s in sentences),
            "paragraphs": [sentences],
        }
    )


def verify_text(n: int, *, unsupported=(), partial=(), reason_secret: str = "") -> str:
    results = []
    for i in range(n):
        if i in unsupported:
            verdict, reason = "unsupported", f"verifier note: claim {i} contradicts context"
        elif i in partial:
            verdict, reason = "partial", f"verifier note: claim {i} overstates context"
        else:
            verdict, reason = "supported", f"verifier note: claim {i} matches context"
        if reason_secret:
            reason = f"{reason} {reason_secret}"
        results.append({"claim_index": i, "verdict": verdict, "reason": reason})
    return json.dumps({"results": results})


def stored_chunk_a() -> StoredChunk:
    return StoredChunk(
        id=101,
        document_id=DOC_ID,
        chunk_id=CHUNK_ID,
        chunk_type="text",
        text=TEXT_A,
        embed_text=TEXT_A,
        token_count=len(TEXT_A.split()),
        section_path=None,
        page_start=1,
        page_end=1,
        continues_from=None,
        html=None,
        embed_sha256="ab" * 32,
        embed_model=LOCAL_EMBED_MODEL,
        vector_dim=4096,
        vector_ref="qdrant:101",
        embed_status="ready",
        embed_error=None,
    )


def block_row(chunk_id: str = CHUNK_ID) -> tuple:
    # (chunk_id, block_id, page_no, order_idx, class, text, html,
    #  bbox_norm, bbox_px, bbox_pdf)
    return (chunk_id, 1, 1, 0, "Paragraph", TEXT_A, None, BBOX_NORM, BBOX_PX, BBOX_PDF)


class FakeChunkRepo:
    def __init__(
        self,
        *,
        chunks: list[StoredChunk] | None = None,
        block_rows: list[tuple] | None = None,
    ) -> None:
        self.chunks = chunks if chunks is not None else [stored_chunk_a()]
        self.block_rows = block_rows if block_rows is not None else [block_row()]
        self.calls: list[dict] = []

    def list_chunks(self, *, document_id: int) -> list[StoredChunk]:
        self.calls.append({"document_id": document_id})
        return [c for c in self.chunks if c.document_id == document_id]

    def list_chunk_blocks(self, *, document_id: int, chunk_ids) -> list[tuple]:
        self.calls.append({"document_id": document_id, "chunk_ids": list(chunk_ids)})
        wanted = set(chunk_ids)
        return [row for row in self.block_rows if row[0] in wanted]


class FakeScopedStore:
    def __init__(self, hits: list[SearchHit]) -> None:
        self.hits = hits
        self.searches: list[dict] = []

    def search_scoped(self, collection, *, vector, collection_id, doc_ids=None, limit=40):
        self.searches.append(
            {"collection": collection, "vector": vector, "collection_id": collection_id,
             "doc_ids": doc_ids, "limit": limit}
        )
        return self.hits[:limit]


class FakeLexicalRepo:
    def __init__(self, hits: list[lexical_mod.LexicalHit]) -> None:
        self.hits = hits
        self.calls: list[dict] = []

    def search_scoped(self, *, collection_id, doc_ids, query, limit):
        self.calls.append({"collection_id": collection_id, "doc_ids": doc_ids,
                           "query": query, "limit": limit})
        return self.hits


class FakeScopeRepo:
    def __init__(self, indexed_ids: list[int]) -> None:
        self.indexed_ids = indexed_ids

    def list_indexed_document_ids(self, *, collection_id):
        return list(self.indexed_ids)


@dataclass
class FakeRepo:
    collections: dict[int, Collection] = field(default_factory=dict)
    documents: dict[int, Document] = field(default_factory=dict)
    conversations: dict[int, Conversation] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)
    _next_id: int = 1

    def dev_user_id(self, *, email: str) -> int:
        return 1

    def _owns(self, collection_id: int, user_id: int) -> bool:
        collection = self.collections.get(collection_id)
        return collection is not None and collection.user_id == user_id

    def get_collection(self, *, collection_id: int, user_id: int):
        collection = self.collections.get(collection_id)
        if collection is None or collection.user_id != user_id:
            return None
        return collection

    def get_conversation(self, *, conversation_id: int, user_id: int):
        conversation = self.conversations.get(conversation_id)
        if conversation is None or not self._owns(conversation.collection_id, user_id):
            return None
        return conversation

    def get_document(self, *, document_id: int, user_id: int):
        document = self.documents.get(document_id)
        if document is None or not self._owns(document.collection_id, user_id):
            return None
        return document

    def add_message(self, *, conversation_id: int, role: str, content,
                    rewritten_query=None, answer_json=None, verifier_json=None,
                    trace_json=None) -> Message:
        message = Message(
            id=self._next_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            rewritten_query=rewritten_query,
            answer_json=answer_json,
            verifier_json=verifier_json,
            trace_json=trace_json,
        )
        self._next_id += 1
        self.messages.append(message)
        return message

    def list_messages(self, *, conversation_id: int) -> list[Message]:
        return [m for m in self.messages if m.conversation_id == conversation_id]


def make_repo(*, confidential: bool = False) -> FakeRepo:
    repo = FakeRepo()
    repo.collections[COLLECTION_ID] = Collection(
        id=COLLECTION_ID, user_id=1, name="atlas", confidential=confidential
    )
    repo.conversations[1] = Conversation(id=1, collection_id=COLLECTION_ID)
    repo.documents[DOC_ID] = Document(
        id=DOC_ID, collection_id=COLLECTION_ID, filename="atlas.pdf", sha256="ab" * 32,
        status="indexed",
    )
    return repo


def dense_hits() -> list[SearchHit]:
    payload = VectorPayload(
        chunk_id=CHUNK_ID,
        doc_id=DOC_ID,
        collection_id=COLLECTION_ID,
        page_start=1,
        page_end=1,
        section_path=None,
        chunk_type="text",
        lang="en",
    )
    return [SearchHit(score=0.8, payload=payload)]


def lexical_hits() -> list[lexical_mod.LexicalHit]:
    return [
        lexical_mod.LexicalHit(
            chunk_id=CHUNK_ID,
            document_id=DOC_ID,
            collection_id=COLLECTION_ID,
            rank=0.7,
            page_start=1,
            page_end=1,
            section_path=None,
            chunk_type="text",
        )
    ]


# Stale vector-store/lexical hits: chunk_id no longer present in PostgreSQL
# (leftover points from an earlier indexing run). They carry no text the
# orchestrator could ground or rerank.
def stale_dense_hit() -> SearchHit:
    return SearchHit(
        score=0.7,
        payload=VectorPayload(
            chunk_id="chunk-stale",
            doc_id=DOC_ID,
            collection_id=COLLECTION_ID,
            page_start=1,
            page_end=1,
            section_path=None,
            chunk_type="table",
            lang="en",
        ),
    )


def stale_lexical_hit() -> lexical_mod.LexicalHit:
    return lexical_mod.LexicalHit(
        chunk_id="chunk-stale",
        document_id=DOC_ID,
        collection_id=COLLECTION_ID,
        rank=0.6,
        page_start=1,
        page_end=1,
        section_path=None,
        chunk_type="table",
    )


def make_services(
    gateway: Any,
    *,
    chunk_repo: FakeChunkRepo | None = None,
    indexed: list[int] | None = None,
    secrets: tuple[str, ...] = (),
    dense: list[SearchHit] | None = None,
    lexical: list[lexical_mod.LexicalHit] | None = None,
) -> ChatServices:
    return ChatServices(
        gateway=gateway,
        vector_store=FakeScopedStore(dense if dense is not None else dense_hits()),
        lexical_repo=FakeLexicalRepo(lexical if lexical is not None else lexical_hits()),
        scope_repo=FakeScopeRepo(indexed if indexed is not None else [DOC_ID]),
        chunk_repo=chunk_repo if chunk_repo is not None else FakeChunkRepo(),
        secrets=secrets,
    )


def make_body(**overrides: Any) -> ChatRequest:
    base: dict[str, Any] = {
        "collection_id": COLLECTION_ID,
        "conversation_id": 1,
        "question": QUESTION,
        "doc_ids": None,
    }
    base.update(overrides)
    return ChatRequest(**base)


def run_stream(
    *,
    gateway: RoleGateway,
    repo: FakeRepo,
    services: ChatServices | None = None,
    body: ChatRequest | None = None,
    collection: Collection | None = None,
    **kwargs: Any,
) -> list[dict]:
    services = services or make_services(gateway)
    collection = collection or repo.collections[COLLECTION_ID]
    return list(
        stream_chat(
            settings=SETTINGS,
            repo=repo,
            services=services,
            body=body or make_body(),
            collection=collection,
            trace_id=TRACE_ID,
            **kwargs,
        )
    )


def event_names(events: list[dict]) -> list[str]:
    return [e["event"] for e in events]


def terminal_events(events: list[dict]) -> list[dict]:
    return [e for e in events if e["event"] in ("answer", "refusal", "failure")]


def assert_no_answer_text(events: list[dict]) -> None:
    for event in events:
        blob = json.dumps(event["data"], ensure_ascii=False)
        assert "summary" not in event["data"], event
        assert "paragraphs" not in event["data"], event
        assert TEXT_A not in blob, event
        assert "32 registered sensor channels" not in blob, event


# ---------------------------------------------------------------------------
# Event contract: order, single terminal event, no premature answer text
# ---------------------------------------------------------------------------


def test_happy_path_streams_statuses_then_one_final_answer_event():
    gateway = happy_gateway()
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events) == [
        "rewriting",
        "retrieving",
        "reranking",
        "answering",
        "verifying",
        "answer",
    ]
    assert len(terminal_events(events)) == 1
    assert events[-1]["event"] == "answer"
    assert events[-1]["data"]["trace_id"] == TRACE_ID


def test_no_answer_text_before_the_answer_event():
    gateway = happy_gateway()
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert_no_answer_text(events[:-1])
    # statuses carry only progress markers, never chunk/answer content
    for event in events[:-1]:
        assert set(event["data"]) <= {"trace_id", "stage", "attempt"}, event


def test_answer_event_carries_display_and_citation_chips():
    gateway = happy_gateway()
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    data = events[-1]["data"]
    assert isinstance(data["message_id"], int)
    assert data["summary"] == "The hub supports 32 channels."
    assert len(data["paragraphs"]) == 1
    sentence = data["paragraphs"][0][0]
    assert sentence["text"] == "The hub supports 32 channels."
    assert sentence["type"] == "claim"
    assert sentence["badge"] is None
    assert sentence["chunk_ids"] == ["C1"]
    assert sentence["quote"] == TEXT_A
    assert sentence["claim_index"] == 0

    assert len(data["citations"]) == 1
    chip = data["citations"][0]
    assert chip["claim_index"] == 0
    assert chip["verdict"] == "supported"
    assert chip["chunk_id"] == "C1"
    assert chip["document_id"] == DOC_ID
    assert chip["match"] == "single_block"
    assert chip["page_number"] == 1
    assert chip["quote"] == TEXT_A
    assert len(chip["blocks"]) == 1
    assert chip["blocks"][0]["class"] == "Paragraph"
    assert chip["blocks"][0]["bbox_pdf"] == BBOX_PDF
    assert chip["blocks"][0]["page_no"] == 1


def test_citation_chip_block_payload_preserves_block_text():
    """P6-T07/UC2: the gold corpus stores table blocks with html=NULL (the
    December parser emitted no structured HTML). The side panel's honest
    fallback renders the stored block text, so the chip wire payload must
    carry it — otherwise the panel can never open on real citations."""
    table_text = "\\begin{tabular}{cc}\nTenure & Accrual \\\\\n3 to 5 & 22 days \\\\\n\\end{tabular}"
    row = (CHUNK_ID, 1, 1, 0, "Table", table_text, None, BBOX_NORM, BBOX_PX, BBOX_PDF)
    gateway = happy_gateway()
    repo = make_repo()
    services = make_services(gateway, chunk_repo=FakeChunkRepo(block_rows=[row]))
    events = run_stream(gateway=gateway, repo=repo, services=services)
    chip = events[-1]["data"]["citations"][0]
    assert chip["match"] == "all_chunk_blocks"  # no block matches the quote text
    assert chip["blocks"][0]["class"] == "Table"
    assert chip["blocks"][0]["html"] is None
    assert chip["blocks"][0]["text"] == table_text


def test_partial_claim_survives_with_visible_badge():
    gateway = happy_gateway(verify=[chat_result(verify_text(1, partial=(0,)))])
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert events[-1]["event"] == "answer"
    sentence = events[-1]["data"]["paragraphs"][0][0]
    assert sentence["badge"] == "partial"
    assert events[-1]["data"]["citations"][0]["verdict"] == "partial"


# ---------------------------------------------------------------------------
# Refusal paths: no answer text, honest reasons
# ---------------------------------------------------------------------------


def test_all_claims_removed_streams_refusal_without_answer_text():
    gateway = happy_gateway(
        answer=[chat_result(answer_text(n_claims=2))],
        verify=[chat_result(verify_text(2, unsupported=(0, 1)))],
    )
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events)[-1] == "refusal"
    assert len(terminal_events(events)) == 1
    data = events[-1]["data"]
    assert "removed all 2" in data["reason"]
    assert_no_answer_text(events)
    assert gateway.count("answer") == 1
    assert gateway.count("verify") == 1


def test_empty_scope_refuses_with_zero_hosted_calls():
    gateway = happy_gateway()
    repo = make_repo()
    services = make_services(gateway, indexed=[])
    events = run_stream(gateway=gateway, repo=repo, services=services)
    assert event_names(events) == ["rewriting", "retrieving", "refusal"]
    assert gateway.calls == [], "empty eligible scope must spend zero hosted calls"
    data = events[-1]["data"]
    assert "reason" in data and data["reason"]
    assert_no_answer_text(events)


def test_below_threshold_abstention_refuses_before_generation():
    gateway = happy_gateway()
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo, abstention_threshold=0.95)
    assert event_names(events) == ["rewriting", "retrieving", "reranking", "refusal"]
    assert gateway.count("answer") == 0
    assert gateway.count("verify") == 0
    assert_no_answer_text(events)


def test_stale_dense_candidate_dropped_before_rerank():
    """A fused candidate with no stored chunk text never reaches the gateway."""
    gateway = happy_gateway()
    repo = make_repo()
    services = make_services(gateway, dense=dense_hits() + [stale_dense_hit()])
    events = run_stream(gateway=gateway, repo=repo, services=services)
    assert event_names(events) == [
        "rewriting", "retrieving", "reranking", "answering", "verifying", "answer",
    ]
    rerank_bodies = [body for role, body in gateway.calls if role == "rerank"]
    assert len(rerank_bodies) == 1
    passages = rerank_bodies[0]["passages"]
    assert len(passages) == 1, "the ungrounded stale candidate must not be scored"
    assert passages[0]["text"] == TEXT_A
    trace = repo.messages[-1].trace_json
    assert trace["outcome"] == "answer"
    assert trace["query_trace"]["fused_count"] == 2
    assert trace["query_trace"]["rerank_input_count"] == 1
    assert [row["chunk_id"] for row in trace["retrieved"]] == [CHUNK_ID]


def test_all_stale_candidates_refuse_without_rerank_calls():
    """Fusion non-empty but nothing grounded: honest refusal, zero hosted calls."""
    gateway = happy_gateway()
    repo = make_repo()
    services = make_services(
        gateway, dense=[stale_dense_hit()], lexical=[stale_lexical_hit()]
    )
    events = run_stream(gateway=gateway, repo=repo, services=services)
    assert event_names(events) == ["rewriting", "retrieving", "refusal"]
    # The only hosted call may be the retrieval embed; nothing may be spent
    # scoring, generating, or verifying ungroundable candidates.
    assert [role for role, _ in gateway.calls] == ["embed"]
    assert_no_answer_text(events)
    trace = repo.messages[-1].trace_json
    assert trace["outcome"] == "refusal"
    assert trace["abstention"]["answerable"] is False
    assert trace["abstention"]["reason"] == "no_candidates"


def test_confidential_collection_refuses_with_zero_calls_and_no_rows():
    gateway = happy_gateway()
    repo = make_repo(confidential=True)
    repo.collections[2] = Collection(id=2, user_id=1, name="secret", confidential=True)
    repo.conversations[2] = Conversation(id=2, collection_id=2)
    events = run_stream(
        gateway=gateway,
        repo=repo,
        body=make_body(collection_id=2, conversation_id=2),
        collection=repo.collections[2],
    )
    assert event_names(events) == ["refusal"]
    assert "confidential" in events[-1]["data"]["reason"].lower()
    assert gateway.calls == []
    assert repo.messages == [], "confidential refusal persists nothing"


# ---------------------------------------------------------------------------
# Failure paths: verifier and generation failures stream failure, never text
# ---------------------------------------------------------------------------


def test_verifier_invalid_output_streams_failure_without_answer_text():
    gateway = happy_gateway(verify=[chat_result("{not valid json")])
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events)[-1] == "failure"
    assert len(terminal_events(events)) == 1
    assert events[-1]["data"]["error"].startswith("verifier_")
    assert_no_answer_text(events)


def test_answer_generation_failure_streams_failure_event():
    gateway = happy_gateway(
        answer=[chat_result("no json here"), chat_result("still no json here")]
    )
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events)[-1] == "failure"
    assert gateway.count("answer") == 2, "one initial call + one bounded repair call"
    assert events[-1]["data"]["error"]
    assert_no_answer_text(events)


def test_rerank_failure_streams_failure_event():
    gateway = RoleGateway({
        "embed": [embed_result()],
        "rerank": [call_result(None, ok=False, error={"kind": "transport_error",
                                                           "message": "outage"})],
        "answer": [chat_result(answer_text())],
        "verify": [chat_result(verify_text(1))],
    })
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events) == ["rewriting", "retrieving", "reranking", "failure"]
    assert events[-1]["data"]["error"]
    assert_no_answer_text(events)


# ---------------------------------------------------------------------------
# Strict regeneration: both rounds stream, answer reflects the final attempt
# ---------------------------------------------------------------------------


def test_strict_regeneration_streams_both_rounds_then_answers():
    gateway = happy_gateway(
        answer=[
            chat_result(answer_text(n_claims=4)),
            chat_result(answer_text(n_claims=4)),
        ],
        verify=[
            chat_result(verify_text(4, unsupported=(0, 2))),
            chat_result(verify_text(4)),
        ],
    )
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo)
    assert event_names(events) == [
        "rewriting",
        "retrieving",
        "reranking",
        "answering",
        "verifying",
        "answering",
        "verifying",
        "answer",
    ]
    data = events[-1]["data"]
    assert len(data["paragraphs"][0]) == 4, "all four claims survive the strict round"
    assistant = repo.messages[-1]
    trace = assistant.trace_json
    assert trace["pipeline"]["regenerations"] == 1
    assert len(assistant.verifier_json) == 2


# ---------------------------------------------------------------------------
# Persistence: user row, assistant row, complete durable trace
# ---------------------------------------------------------------------------


def test_turn_persists_rewrite_user_row_and_full_assistant_trace():
    gateway = RoleGateway({
        "rewrite": [chat_result(STANDALONE)],
        "embed": [embed_result()],
        "rerank": [rerank_result(0.9)],
        "answer": [chat_result(answer_text())],
        "verify": [chat_result(verify_text(1))],
    })
    repo = make_repo()
    events = run_stream(gateway=gateway, repo=repo, body=make_body(question="What does it do?"))
    assert events[-1]["event"] == "answer"

    user_rows = [m for m in repo.messages if m.role == "user"]
    assistant_rows = [m for m in repo.messages if m.role == "assistant"]
    assert len(user_rows) == 1 and len(assistant_rows) == 1
    user_row = user_rows[0]
    assert user_row.content == "What does it do?"
    assert user_row.rewritten_query == STANDALONE

    # retrieval used the standalone query, never the anaphoric original
    embed_body = next(body for role, body in gateway.calls if role == "embed")
    assert embed_body["input"] == [STANDALONE]

    assistant = assistant_rows[0]
    assert assistant.content == "The hub supports 32 channels."
    assert assistant.answer_json["summary"] == "The hub supports 32 channels."
    assert len(assistant.answer_json["citations"]) == 1
    assert len(assistant.verifier_json) == 1
    assert assistant.verifier_json[0]["status"] == "ok"

    trace = assistant.trace_json
    assert trace["trace_id"] == TRACE_ID
    assert trace["outcome"] == "answer"
    assert trace["collection_id"] == COLLECTION_ID
    assert trace["conversation_id"] == 1
    assert set(trace["models"]) == {"rewrite", "embed", "rerank", "answer", "verify"}
    assert trace["models"]["embed"] == LOCAL_EMBED_MODEL
    assert trace["models"]["rewrite"]
    assert set(trace["gateway_calls"]) >= {"rewrite", "embed", "rerank", "answer", "verify", "total"}
    assert trace["gateway_calls"]["total"] == sum(
        trace["gateway_calls"][r] for r in ("rewrite", "embed", "rerank", "answer", "verify")
    )
    assert set(trace["latency_ms"]) >= {
        "rewriting", "retrieving", "reranking", "answering", "verifying", "total",
    }
    assert trace["rewrite"]["performed"] is True
    assert trace["rewrite"]["standalone_query"] == STANDALONE
    assert len(trace["retrieved"]) == 1
    retrieved = trace["retrieved"][0]
    assert retrieved["chunk_id"] == CHUNK_ID
    assert retrieved["document_id"] == DOC_ID
    assert retrieved["rerank_score"] == 0.9
    assert "dense_score" in retrieved and "lexical_score" in retrieved
    assert "page_start" in retrieved and "page_end" in retrieved
    assert trace["abstention"]["answerable"] is True
    # P4-T08: the label map makes citation chips resolvable to stored chunks
    # in recorded traces (chips cite C1..Cn labels, not database chunk ids).
    assert trace["context"]["labels"] == {"C1": CHUNK_ID}
    assert len(trace["citations"]) == 1
    assert trace["created_at"]


def test_trace_is_redacted_of_planted_secrets():
    secret = "SECRET-T07-9"
    gateway = happy_gateway(
        verify=[chat_result(verify_text(1, reason_secret=secret))]
    )
    repo = make_repo()
    services = make_services(gateway, secrets=(secret,))
    events = run_stream(gateway=gateway, repo=repo, services=services)
    assert events[-1]["event"] == "answer"
    assistant = repo.messages[-1]
    blob = json.dumps(
        [assistant.answer_json, assistant.verifier_json, assistant.trace_json],
        ensure_ascii=False,
    )
    assert secret not in blob
    assert "[REDACTED]" in json.dumps(assistant.verifier_json)


def test_disconnect_persists_honest_disconnected_outcome():
    gateway = happy_gateway()
    repo = make_repo()
    stream = stream_chat(
        settings=SETTINGS,
        repo=repo,
        services=make_services(gateway),
        body=make_body(),
        collection=repo.collections[COLLECTION_ID],
        trace_id=TRACE_ID,
    )
    seen: list[str] = []
    for event in stream:
        seen.append(event["event"])
        if event["event"] == "answering":
            break
    stream.close()

    assert "answer" not in seen
    user_rows = [m for m in repo.messages if m.role == "user"]
    assistant_rows = [m for m in repo.messages if m.role == "assistant"]
    assert len(user_rows) == 1, "the user row survives a mid-pipeline disconnect"
    assert len(assistant_rows) == 1
    assistant = assistant_rows[0]
    # messages.content is TEXT NOT NULL: "" honestly means "nothing displayed"
    assert assistant.content == ""
    assert assistant.answer_json is None
    assert assistant.trace_json["outcome"] == "disconnected"


# ---------------------------------------------------------------------------
# Citation provenance degradation: no blocks -> honest all_chunk_blocks
# ---------------------------------------------------------------------------


def test_missing_block_provenance_degrades_honestly():
    gateway = happy_gateway()
    repo = make_repo()
    services = make_services(gateway, chunk_repo=FakeChunkRepo(block_rows=[]))
    events = run_stream(gateway=gateway, repo=repo, services=services)
    assert events[-1]["event"] == "answer"
    chip = events[-1]["data"]["citations"][0]
    assert chip["match"] == "all_chunk_blocks"
    assert chip["blocks"] == []
    assert chip["reason"], "degradation must state why, never guess a highlight"


# ---------------------------------------------------------------------------
# Router: scope/ownership 404s, malformed body 422, SSE wire format
# ---------------------------------------------------------------------------


def make_client(repo: FakeRepo, services: Any) -> TestClient:
    app = create_app(SETTINGS, repo, chat_services=services)
    return TestClient(app)


def test_router_missing_question_is_422():
    gateway = happy_gateway()
    repo = make_repo()
    client = make_client(repo, make_services(gateway))
    response = client.post(
        "/chat", json={"collection_id": COLLECTION_ID, "conversation_id": 1}
    )
    assert response.status_code == 422


def test_router_unknown_conversation_is_404():
    gateway = happy_gateway()
    repo = make_repo()
    client = make_client(repo, make_services(gateway))
    response = client.post(
        "/chat",
        json={"collection_id": COLLECTION_ID, "conversation_id": 99, "question": QUESTION},
    )
    assert response.status_code == 404
    assert gateway.calls == []


def test_router_conversation_collection_mismatch_is_404():
    gateway = happy_gateway()
    repo = make_repo()
    repo.collections[2] = Collection(id=2, user_id=1, name="other")
    repo.conversations[2] = Conversation(id=2, collection_id=2)
    client = make_client(repo, make_services(gateway))
    response = client.post(
        "/chat",
        json={"collection_id": COLLECTION_ID, "conversation_id": 2, "question": QUESTION},
    )
    assert response.status_code == 404


def test_router_doc_outside_collection_is_404():
    gateway = happy_gateway()
    repo = make_repo()
    repo.documents[11] = Document(
        id=11, collection_id=2, filename="other.pdf", sha256="cd" * 32, status="indexed"
    )
    repo.collections[2] = Collection(id=2, user_id=1, name="other")
    client = make_client(repo, make_services(gateway))
    response = client.post(
        "/chat",
        json={
            "collection_id": COLLECTION_ID,
            "conversation_id": 1,
            "question": QUESTION,
            "doc_ids": [11],
        },
    )
    assert response.status_code == 404
    assert gateway.calls == []


def test_router_streams_sse_wire_format_with_answer_last():
    gateway = happy_gateway()
    repo = make_repo()
    client = make_client(repo, make_services(gateway))
    response = client.post(
        "/chat",
        json={
            "collection_id": COLLECTION_ID,
            "conversation_id": 1,
            "question": QUESTION,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers.get("cache-control") == "no-cache"
    assert response.headers.get("x-accel-buffering") == "no"

    lines = response.text.splitlines()
    event_lines = [line.split(": ", 1)[1] for line in lines if line.startswith("event: ")]
    data_lines = [line[len("data: "):] for line in lines if line.startswith("data: ")]
    assert event_lines == [
        "rewriting",
        "retrieving",
        "reranking",
        "answering",
        "verifying",
        "answer",
    ]
    payloads = [json.loads(line) for line in data_lines]
    assert len(payloads) == len(event_lines)
    assert all(payload["trace_id"] for payload in payloads)
    assert "summary" in payloads[-1]
    assert any("summary" in payload for payload in payloads[:-1]) is False


# ---------------------------------------------------------------------------
# Rewrite-history hygiene (incident 2027-01-01): assistant refusal/failure
# boilerplate must never enter the query-rewrite context. A persisted
# abstention refusal was previously fed to the rewriter as ordinary assistant
# history, which echoed the boilerplate back as the "standalone query" and
# poisoned retrieval on every subsequent turn of the conversation.
# ---------------------------------------------------------------------------

REFUSAL_BOILERPLATE = (
    "Retrieval confidence for that question is below the calibrated "
    "abstention threshold; I will not answer without grounding."
)


def seed_mixed_history(repo: FakeRepo) -> None:
    repo.add_message(
        conversation_id=1, role="user", content="what is the meal reimbursement"
    )
    repo.add_message(
        conversation_id=1, role="assistant", content=REFUSAL_BOILERPLATE,
        trace_json={"outcome": "refusal", "refusal_reason": REFUSAL_BOILERPLATE},
    )
    repo.add_message(
        conversation_id=1, role="assistant", content="The hub supports 32 channels.",
        answer_json={"summary": "The hub supports 32 channels."},
        trace_json={"outcome": "answer"},
    )
    repo.add_message(
        conversation_id=1, role="assistant",
        content="The pipeline could not complete; no answer was generated.",
        trace_json={"outcome": "failure"},
    )


def test_rewrite_history_excludes_refusal_and_failure_boilerplate():
    gateway = happy_gateway(rewrite=[chat_result("Atlas sensor hub channels")])
    repo = make_repo()
    seed_mixed_history(repo)
    events = run_stream(gateway=gateway, repo=repo)

    rewrite_bodies = [body for role, body in gateway.calls if role == "rewrite"]
    assert len(rewrite_bodies) == 1
    sent_contents = [m["content"] for m in rewrite_bodies[0]["messages"]]
    # Boilerplate refusal/failure never reaches the rewriter...
    assert REFUSAL_BOILERPLATE not in sent_contents
    assert "The pipeline could not complete; no answer was generated." not in sent_contents
    # ...while real user questions and grounded assistant answers do.
    assert "what is the meal reimbursement" in sent_contents
    assert "The hub supports 32 channels." in sent_contents
    assert QUESTION in sent_contents  # the latest question is always last

    assert event_names(events)[-1] == "answer"


def test_rewrite_skipped_when_history_is_only_refusal_boilerplate():
    # No "rewrite" script: any gateway rewrite call raises inside RoleGateway.
    gateway = happy_gateway()
    repo = make_repo()
    repo.add_message(
        conversation_id=1, role="assistant", content=REFUSAL_BOILERPLATE,
        trace_json={"outcome": "refusal"},
    )
    events = run_stream(gateway=gateway, repo=repo)
    assert "rewrite" not in gateway.roles()
    assert event_names(events)[-1] == "answer"
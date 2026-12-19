"""P4-T06: citation resolution to page + block bboxes (PRD FR-VER-5, FR-CHK-8).

Two layers, both offline (zero hosted calls; conftest blocks sockets):

1. pure resolver ``apps/api/verifier/citations.py`` — for each surviving
   claim, search ONLY the blocks inside its cited chunk and select the block
   best matching the normalized quote; no unique single-block match -> ALL
   blocks of the chunk instead of guessing; multi-page table/continuation
   mappings preserved; every cited chunk resolved independently.
2. router endpoints on ``apps/api/routers/documents.py`` —
   ``GET /documents/{id}/pages/{n}/blocks`` and the original-file endpoint
   ``GET /documents/{id}/file``, both scope-checked through the dev identity
   and the collection ownership chain, with correct content disposition.

Quote scoring reuses the frozen P4-T03 machinery (normalize_text +
partial_ratio, threshold from config/verification.yaml, default 92).
"""

from __future__ import annotations

import io
import socket
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.db.models import Collection, Document, Page
from apps.api.main import create_app
from apps.api.services.storage import store_original, validate_upload
from apps.api.verifier.citations import (
    ChunkBlock,
    ChunkSource,
    CitationClaim,
    resolve_citations,
)

TEXT_A = "The Atlas Sensor Hub supports up to 32 registered sensor channels."
BBOX = [10.0, 20.0, 300.0, 80.0]
BBOX_PX = [20.0, 40.0, 600.0, 160.0]

# Captured before conftest patches them (same reason as tests/test_upload.py).
_REAL = (socket.create_connection, socket.socket.connect, socket.socket.connect_ex)


@pytest.fixture(autouse=True)
def _restore_sockets_for_asgi(monkeypatch):
    monkeypatch.setattr(socket, "create_connection", _REAL[0])
    monkeypatch.setattr(socket.socket, "connect", _REAL[1])
    monkeypatch.setattr(socket.socket, "connect_ex", _REAL[2])


# -- resolver fixtures ---------------------------------------------------------


def blk(
    block_id: int,
    page_no: int,
    order_idx: int,
    text: str,
    *,
    class_: str = "Paragraph",
    bbox=BBOX,
    html: str | None = None,
) -> ChunkBlock:
    return ChunkBlock(
        block_id=block_id,
        page_no=page_no,
        order_idx=order_idx,
        class_=class_,
        bbox_norm=[0.01, 0.02, 0.3, 0.08],
        bbox_px=BBOX_PX,
        bbox_pdf=bbox,
        text=text,
        html=html,
    )


def source(
    chunk_id: str,
    blocks: list[ChunkBlock],
    *,
    document_id: int = 7,
    page_start: int | None = None,
    page_end: int | None = None,
    continues_from: str | None = None,
    html: str | None = None,
) -> ChunkSource:
    return ChunkSource(
        chunk_id=chunk_id,
        document_id=document_id,
        page_start=page_start if page_start is not None else blocks[0].page_no,
        page_end=page_end if page_end is not None else blocks[-1].page_no,
        continues_from=continues_from,
        html=html,
        blocks=tuple(blocks),
    )


def claim(
    claim_index: int,
    quote: str = TEXT_A,
    chunk_ids: tuple[str, ...] = ("C1",),
    verdict: str = "supported",
) -> CitationClaim:
    return CitationClaim(claim_index=claim_index, quote=quote, chunk_ids=chunk_ids, verdict=verdict)


def one_chunk() -> list[ChunkSource]:
    """C1: three blocks on page 1; block 2 carries the exact quote text."""
    return [
        source("C1", [
            blk(1, 1, 0, "Section 3 Risks"),
            blk(2, 1, 1, TEXT_A),
            blk(3, 1, 2, "The buffer retains up to 30 days of data."),
        ]),
    ]


# -- resolver: exact / fuzzy / ambiguous / no match ----------------------------


def test_exact_match_selects_the_single_block_with_page_and_bbox():
    results = resolve_citations([claim(0)], one_chunk())
    assert len(results) == 1
    r = results[0]
    assert r.claim_index == 0
    assert r.verdict == "supported"
    assert r.chunk_id == "C1"
    assert r.document_id == 7
    assert r.match == "single_block"
    assert r.page_number == 1
    assert len(r.blocks) == 1
    b = r.blocks[0]
    assert (b.block_id, b.order_idx, b.page_no) == (2, 1, 1)
    assert b.bbox_pdf == BBOX
    assert b.bbox_px == BBOX_PX
    assert b.class_ == "Paragraph"
    assert r.best_score == 100.0
    assert r.reason is None


def test_fuzzy_match_within_threshold_selects_that_block():
    # one character dropped: normalized partial ratio stays >= 92 (default)
    quote = TEXT_A.replace("channels.", "channel.")
    results = resolve_citations([claim(0, quote)], one_chunk())
    r = results[0]
    assert r.match == "single_block"
    assert r.blocks[0].block_id == 2
    assert r.best_score < 100.0
    assert r.best_score >= 92.0


def test_ambiguous_top_score_falls_back_to_all_chunk_blocks():
    two = [source("C1", [blk(1, 1, 0, TEXT_A), blk(2, 2, 0, TEXT_A)])]
    r = resolve_citations([claim(0)], two)[0]
    assert r.match == "all_chunk_blocks"
    assert r.page_number is None  # spans pages; no single region claimed
    assert [(b.block_id, b.page_no, b.order_idx) for b in r.blocks] == [(1, 1, 0), (2, 2, 0)]
    assert "tie" in (r.reason or "")


def test_no_block_reaching_threshold_falls_back_without_guessing():
    r = resolve_citations([claim(0, "The hub flies to the moon.")], one_chunk())[0]
    assert r.match == "all_chunk_blocks"
    assert r.page_number is None
    assert [b.block_id for b in r.blocks] == [1, 2, 3]  # every block of the chunk
    assert r.best_score < 92.0
    assert r.reason is not None


def test_empty_quote_falls_back_deterministically():
    r = resolve_citations([claim(0, "   ")], one_chunk())[0]
    assert r.match == "all_chunk_blocks"
    assert r.best_score is None
    assert "empty quote" in (r.reason or "")


def test_threshold_parameter_overrides_the_frozen_default():
    quote = TEXT_A.replace("channels.", "channel.")  # ratio in [92, 100)
    sources = one_chunk()
    assert resolve_citations([claim(0, quote)], sources)[0].match == "single_block"
    tight = resolve_citations([claim(0, quote)], sources, threshold=100.0)[0]
    assert tight.match == "all_chunk_blocks"


# -- resolver: tables, continuations, isolation, malformed data ----------------


def test_multi_page_table_continuation_mapping_preserved():
    table_html = "<table><tr><td>32 channels</td></tr></table>"
    chunk = source("C9", [
        blk(91, 3, 0, "Table 2: channel capacity (continued)", class_="Table", html=table_html),
        blk(92, 4, 0, TEXT_A, class_="Table", html=table_html),
        blk(93, 4, 1, "End of table.", class_="Table", html=table_html),
    ], page_start=3, page_end=4, continues_from="C8", html=table_html)
    exact = resolve_citations([claim(0, chunk_ids=("C9",))], [chunk])[0]
    assert exact.match == "single_block"
    assert exact.page_number == 4
    assert (exact.page_start, exact.page_end, exact.continues_from) == (3, 4, "C8")
    # a table part split across pages: an ambiguous quote yields the full
    # multi-page mapping, every block of the chunk with its own page
    amb = source("C9", [
        blk(91, 3, 0, "Continued.", class_="Table", html=table_html),
        blk(92, 4, 0, "Continued.", class_="Table", html=table_html),
    ], page_start=3, page_end=4, continues_from="C8", html=table_html)
    ambiguous = resolve_citations([claim(0, "Continued.", chunk_ids=("C9",))], [amb])[0]
    assert ambiguous.match == "all_chunk_blocks"
    assert [(b.block_id, b.page_no) for b in ambiguous.blocks] == [(91, 3), (92, 4)]


def test_blocks_outside_the_cited_chunk_are_never_selected():
    sources = [
        source("C1", [blk(1, 1, 0, "Section 3 Risks")]),  # cited chunk: no match
        source("C2", [blk(2, 1, 5, TEXT_A)]),  # perfect match lives in ANOTHER chunk
    ]
    r = resolve_citations([claim(0)], sources)[0]
    assert r.chunk_id == "C1"
    assert r.match == "all_chunk_blocks"
    assert [b.block_id for b in r.blocks] == [1]  # C2's perfect block untouched
    assert all(b.block_id != 2 for b in r.blocks)


def test_multiple_citations_on_one_claim_resolve_independently():
    sources = [
        source("C1", [blk(1, 1, 0, "Section 3 Risks"), blk(2, 1, 1, TEXT_A)]),
        source("C2", [blk(3, 2, 0, TEXT_A), blk(4, 2, 1, TEXT_A)], document_id=7),
    ]
    results = resolve_citations([claim(0, chunk_ids=("C2", "C1"))], sources)
    assert [(r.chunk_id, r.match) for r in results] == [("C2", "all_chunk_blocks"), ("C1", "single_block")]
    assert results[0].page_number is None
    assert results[1].blocks[0].block_id == 2


def test_unknown_chunk_is_an_honest_unavailable_resolution():
    r = resolve_citations([claim(0, chunk_ids=("C404",))], one_chunk())[0]
    assert r.match == "chunk_unavailable"
    assert r.document_id is None
    assert r.blocks == ()
    assert r.page_number is None
    assert "C404" in (r.reason or "")


def test_malformed_bboxes_pass_through_without_crashing():
    chunk = source("C1", [
        blk(1, 1, 0, TEXT_A, bbox=None),
        blk(2, 1, 1, "other", bbox="not-a-bbox"),  # type: ignore[arg-type]
    ])
    r = resolve_citations([claim(0)], [chunk])[0]
    assert r.match == "single_block"
    assert r.blocks[0].bbox_pdf is None
    r2 = resolve_citations([claim(0, "other")], [chunk])[0]
    assert r2.blocks[0].bbox_pdf == "not-a-bbox"


def test_verdict_passthrough_and_deterministic_order():
    sources = one_chunk()
    claims = [claim(3, verdict="partial"), claim(1, quote="no match here")]
    first = resolve_citations(claims, sources)
    second = resolve_citations(claims, sources)
    assert first == second  # deterministic: same input -> identical output
    assert [r.claim_index for r in first] == [3, 1]  # input order preserved
    assert first[0].verdict == "partial"
    assert first[1].verdict == "supported"


# -- router: page blocks + original file ---------------------------------------


@dataclass
class FakeRepo:
    collections: dict[int, Collection] = field(default_factory=dict)
    documents: dict[int, Document] = field(default_factory=dict)
    pages: dict[int, list[Page]] = field(default_factory=dict)
    blocks: dict[int, list[tuple]] = field(default_factory=dict)

    def dev_user_id(self, *, email: str) -> int:
        return 1

    def get_collection(self, *, collection_id: int, user_id: int) -> Collection | None:
        c = self.collections.get(collection_id)
        return c if c is not None and c.user_id == user_id else None

    def get_document(self, *, document_id: int, user_id: int) -> Document | None:
        d = self.documents.get(document_id)
        if d is None:
            return None
        c = self.collections.get(d.collection_id)
        return d if c is not None and c.user_id == user_id else None

    def list_pages(self, *, document_id: int) -> list[Page]:
        return self.pages.get(document_id, [])

    def list_document_blocks(self, *, document_id: int) -> list[tuple]:
        return self.blocks.get(document_id, [])


PDF = b"%PDF-1.4 fake but valid magic\n" + b"x" * 32


def make_client(tmp_path: Path) -> tuple[TestClient, FakeRepo, Path]:
    settings = Settings(
        environment="test",
        fixtures_only=True,
        development_user_id="dev-local",
        log_level="INFO",
        upload_max_bytes=1024 * 1024,
    )
    repo = FakeRepo()
    root = tmp_path / "storage"
    app = create_app(settings, repo, storage_root=root)
    return TestClient(app), repo, root


def seed_document(repo: FakeRepo, *, document_id: int = 10, owner: int = 1,
                  filename: str = "report.pdf", sha256: str = "ab" * 32) -> Document:
    repo.collections[1] = Collection(id=1, user_id=owner, name="papers", confidential=False)
    doc = Document(id=document_id, collection_id=1, filename=filename, sha256=sha256)
    repo.documents[document_id] = doc
    repo.pages[document_id] = [
        Page(id=document_id * 10 + 1, document_id=document_id, page_no=1),
        Page(id=document_id * 10 + 2, document_id=document_id, page_no=2),
    ]
    # row shape: (block_id, page_id, page_no, order_idx, class, text, html,
    #             bbox_norm, bbox_px, bbox_pdf)
    repo.blocks[document_id] = [
        (1, document_id * 10 + 1, 1, 0, "Paragraph", "Section 3 Risks", None,
         [0.01, 0.02, 0.3, 0.08], BBOX_PX, [10.0, 20.0, 300.0, 60.0]),
        (2, document_id * 10 + 1, 1, 1, "Paragraph", TEXT_A, None,
         [0.01, 0.1, 0.3, 0.16], BBOX_PX, BBOX),
        (3, document_id * 10 + 2, 2, 0, "Table", "tbl text", "<table>t</table>",
         None, None, None),
    ]
    return doc


def test_page_blocks_endpoint_returns_ordered_bboxes(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo)
    r = client.get("/documents/10/pages/1/blocks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_id"] == 10
    assert body["page_no"] == 1
    assert [b["block_id"] for b in body["blocks"]] == [1, 2]
    assert body["blocks"][1]["class"] == "Paragraph"
    assert body["blocks"][1]["bbox_pdf"] == BBOX
    assert body["blocks"][1]["text"] == TEXT_A


def test_page_blocks_second_page_includes_table_html(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo)
    body = client.get("/documents/10/pages/2/blocks").json()
    assert body["blocks"][0]["class"] == "Table"
    assert body["blocks"][0]["html"] == "<table>t</table>"


def test_page_blocks_unknown_page_or_document_404(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo)
    assert client.get("/documents/10/pages/9/blocks").status_code == 404
    assert client.get("/documents/99/pages/1/blocks").status_code == 404


def test_page_blocks_scope_check_other_users_document_404(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo, document_id=11, owner=2)
    assert client.get("/documents/11/pages/1/blocks").status_code == 404


def test_file_endpoint_serves_original_with_content_disposition(tmp_path):
    import hashlib

    client, repo, root = make_client(tmp_path)
    upload = validate_upload("report.pdf", io.BytesIO(PDF), max_bytes=1024 * 1024)
    assert hashlib.sha256(PDF).hexdigest() == upload.sha256
    store_original(root, upload)
    seed_document(repo, sha256=upload.sha256)
    r = client.get("/documents/10/file")
    assert r.status_code == 200, r.text
    assert r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert "report.pdf" in disposition


def test_file_endpoint_missing_original_404(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo)  # no file ever stored under this sha
    assert client.get("/documents/10/file").status_code == 404


def test_file_endpoint_scope_check_other_users_document_404(tmp_path):
    client, repo, _ = make_client(tmp_path)
    seed_document(repo, document_id=11, owner=2)
    assert client.get("/documents/11/file").status_code == 404
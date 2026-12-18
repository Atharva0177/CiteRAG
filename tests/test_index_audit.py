"""P2-T08 index audit + quota report tests.

Offline tests exercise the pure audit checks over synthetic row records and
the extended chunk planner over seeded block rows (no database, no network;
conftest blocks sockets). PostgreSQL-backed tests — the full pipeline plus
the committed audit CLI's exit codes — run only when CITTERAG_PG_DSN is set.

The audit CLI must FAIL on: over-limit chunks, unmapped provenance, duplicate
rows/vectors, and nonzero embedding calls on identical reingestion (TASKS.md
P2-T08 Verify); every failure mode gets a negative test here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from apps.api.nim_gateway.contracts import EXPECTED_MODELS
from apps.api.nim_gateway.rate_limit import LedgerEntry
from apps.worker.tasks.embed import normalize_embed_text, sha256_text
from packages.chunking.limits import load_limits
from packages.chunking.tokenizer import WhitespaceProxyCounter
from packages.eval import report_quota
from packages.eval.audit_index import (
    BlockAuditRow,
    CacheAuditRow,
    ChunkAuditRow,
    DocumentAuditRow,
    audit_document_status,
    audit_duplicates,
    audit_lexical,
    audit_limits,
    audit_provenance,
    audit_reingestion,
    audit_vector_payload,
    run_audit,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")
MODEL = EXPECTED_MODELS["embed"]
LIMITS = load_limits(REPO_ROOT / "config" / "chunking.yaml")
COUNTER = WhitespaceProxyCounter()


_UNSET = object()


def _row(**overrides) -> ChunkAuditRow:
    fields: dict = dict(
        id=1,
        document_id=1,
        chunk_id="chunk-0000",
        chunk_type="text",
        text="alpha beta gamma",
        embed_text="alpha beta gamma",
        token_count=3,
        section_path=None,
        page_start=1,
        page_end=1,
        continues_from=None,
        html=None,
        embed_sha256=_UNSET,
        embed_model=_UNSET,
        vector_dim=_UNSET,
        vector_ref=_UNSET,
        embed_status="embedded",
        tsv_present=True,
        block_links=((101, 0),),
    )
    fields.update(overrides)
    if fields["embed_sha256"] is _UNSET:
        fields["embed_sha256"] = sha256_text(normalize_embed_text(fields["embed_text"]))
    if fields["embed_model"] is _UNSET:
        fields["embed_model"] = MODEL
    if fields["vector_dim"] is _UNSET:
        fields["vector_dim"] = 8
    if fields["vector_ref"] is _UNSET:
        from apps.worker.tasks.embed import vector_ref_for

        fields["vector_ref"] = vector_ref_for(
            fields["embed_model"], fields["embed_sha256"],
            fields["document_id"], fields["chunk_id"],
        )
    return ChunkAuditRow(**fields)


def _cache(row: ChunkAuditRow, **overrides) -> CacheAuditRow:
    fields: dict = dict(
        text_sha256=row.embed_sha256,
        model=row.embed_model,
        vector_dim=row.vector_dim,
        vector_ref=row.vector_ref,
        vector_len=row.vector_dim,
    )
    fields.update(overrides)
    return CacheAuditRow(**fields)


def _block(block_id: int, *, document_id: int = 1, page_no: int = 1, has_bbox: bool = True) -> BlockAuditRow:
    return BlockAuditRow(id=block_id, document_id=document_id, page_no=page_no, has_bbox=has_bbox)


def _doc(document_id: int = 1, status: str = "indexed") -> DocumentAuditRow:
    return DocumentAuditRow(id=document_id, status=status)


def _findings_fail(findings) -> list:
    return [f for f in findings if f.level == "FAIL"]


# -- limits ------------------------------------------------------------------


def test_limits_flags_chunk_over_safe_max():
    clean = _row()
    assert audit_limits([clean], LIMITS, COUNTER) == []
    over = _row(chunk_id="chunk-9999", embed_text="x" * (LIMITS.safe_max_chars_per_input + 1))
    findings = _findings_fail(audit_limits([over], LIMITS, COUNTER))
    assert len(findings) == 1
    assert findings[0].check == "limits"
    assert "chunk-9999" in findings[0].detail


# -- provenance --------------------------------------------------------------


def test_provenance_flags_unmapped_chunk():
    findings = _findings_fail(audit_provenance([_row(block_links=())], [_block(101)]))
    assert len(findings) == 1
    assert findings[0].check == "provenance"
    assert "chunk-0000" in findings[0].detail


def test_provenance_flags_cross_document_block_link():
    row = _row(block_links=((999, 0),))
    findings = _findings_fail(audit_provenance([row], [_block(101), _block(999, document_id=2)]))
    assert len(findings) == 1
    assert "999" in findings[0].detail


def test_provenance_flags_missing_bbox():
    findings = _findings_fail(audit_provenance([_row()], [_block(101, has_bbox=False)]))
    assert len(findings) == 1
    assert "bbox" in findings[0].detail.lower()


def test_provenance_flags_page_range_mismatch():
    findings = _findings_fail(audit_provenance([_row()], [_block(101, page_no=5)]))
    assert len(findings) == 1
    assert findings[0].check == "provenance"


def test_provenance_flags_bad_continuation_links():
    missing = _row(id=2, chunk_id="chunk-0001", continues_from=99)
    later = _row(id=2, chunk_id="chunk-0001", continues_from=5)
    other_doc = _row(id=2, document_id=2, chunk_id="chunk-0001", continues_from=1)
    blocks = [_block(101)]
    for row in (missing, later, other_doc):
        findings = _findings_fail(audit_provenance([_row(), row], blocks))
        assert any("continues_from" in f.detail for f in findings), f"no finding for {row.chunk_id}"


def test_provenance_clean_passes():
    first = _row(id=1, chunk_id="chunk-0000")
    second = _row(id=2, chunk_id="chunk-0001", continues_from=1)
    assert _findings_fail(audit_provenance([first, second], [_block(101)])) == []


# -- duplicates ---------------------------------------------------------------


def test_duplicates_flags_duplicate_chunk_rows():
    row = _row()
    findings = _findings_fail(audit_duplicates([row, _row()], [_cache(row)]))
    assert any(f.check == "duplicates" for f in findings)


def test_duplicates_flags_cross_document_vector_ref():
    row_a = _row(id=1, document_id=1, chunk_id="chunk-0000")
    row_b = _row(id=2, document_id=2, chunk_id="chunk-0000", vector_ref=row_a.vector_ref)
    findings = _findings_fail(audit_duplicates([row_a, row_b], [_cache(row_a), _cache(row_b)]))
    assert any("vector_ref" in f.detail for f in findings)


def test_duplicates_flags_shared_vector_ref_within_document():
    # Refs are per-chunk, so a shared ref can only mean corruption or legacy
    # text-level data (the pre-fix scheme keyed refs on the content hash and
    # identical-text chunks shared one). Either way the store keys points by
    # ref, so the second upsert would silently overwrite the first — the audit
    # must fail, in-document or cross-document.
    row_a = _row(id=1, chunk_id="chunk-0000")
    row_b = _row(id=2, chunk_id="chunk-0001", vector_ref=row_a.vector_ref)
    findings = _findings_fail(audit_duplicates([row_a, row_b], [_cache(row_a)]))
    assert any("vector_ref" in f.detail for f in findings)


def test_identical_text_within_document_gets_distinct_refs_and_passes():
    # Regression for the gold-corpus collision: two chunks of ONE document
    # with byte-identical embed text (table continuation parts at a split
    # boundary). Per-chunk refs keep both independently retrievable; the
    # duplicate and payload audits must pass.
    row_a = _row(id=1, chunk_id="chunk-0000", text="delta epsilon zeta",
                 embed_text="delta epsilon zeta")
    row_b = _row(id=2, chunk_id="chunk-0001", text="delta epsilon zeta",
                 embed_text="delta epsilon zeta")
    assert row_a.vector_ref != row_b.vector_ref
    cache = _cache(row_a)  # one cache row serves both (text+model keyed)
    assert _findings_fail(audit_duplicates([row_a, row_b], [cache])) == []
    assert _findings_fail(audit_vector_payload([row_a, row_b], [cache])) == []


def test_duplicates_flags_duplicate_cache_rows():
    row = _row()
    findings = _findings_fail(audit_duplicates([row], [_cache(row), _cache(row)]))
    assert any(f.check == "duplicates" for f in findings)


def test_duplicates_clean_passes():
    # Same natural chunk_id in two documents with identical text: distinct
    # rows and distinct per-chunk vector refs — legitimate, not duplicates.
    # (Pre-fix, refs were content-level, so this shape shared one Qdrant point
    # id; per-chunk refs keep every chunk independently retrievable while the
    # embed cache still deduplicates the identical text into one call.)
    row_a = _row(id=1, chunk_id="chunk-0000")
    row_b = _row(id=2, document_id=2, chunk_id="chunk-0000", text="alpha beta gamma",
                 embed_text="alpha beta gamma")
    assert row_a.vector_ref != row_b.vector_ref
    # One cache row per (text, model) serves both chunks — as the PK enforces.
    assert _findings_fail(audit_duplicates([row_a, row_b], [_cache(row_a)])) == []


# -- vector payload ------------------------------------------------------------


def test_vector_payload_flags_missing_identity():
    row = _row(vector_ref=None)
    findings = _findings_fail(audit_vector_payload([row], [_cache(row)]))
    assert any("vector_ref" in f.detail for f in findings)


def test_vector_payload_flags_sha_mismatch():
    row = _row(embed_sha256=sha256_text("different text"))
    findings = _findings_fail(audit_vector_payload([row], []))
    assert any("sha" in f.detail.lower() for f in findings)


def test_vector_payload_flags_ref_mismatch():
    row = _row(vector_ref="not-a-uuid5")
    findings = _findings_fail(audit_vector_payload([row], [_cache(row, vector_ref="not-a-uuid5")]))
    assert any("vector_ref" in f.detail for f in findings)


def test_vector_payload_flags_missing_cache_entry():
    row = _row()
    findings = _findings_fail(audit_vector_payload([row], []))
    assert any("cache" in f.detail.lower() for f in findings)


def test_vector_payload_orphan_cache_entry_is_warn_only():
    row = _row()
    orphan = CacheAuditRow(
        text_sha256=sha256_text("never referenced"),
        model=MODEL,
        vector_dim=8,
        vector_ref="ref-x",
        vector_len=8,
    )
    findings = audit_vector_payload([row], [_cache(row), orphan])
    assert _findings_fail(findings) == []
    assert any(f.level == "WARN" for f in findings)


def test_vector_payload_clean_passes():
    row = _row()
    assert _findings_fail(audit_vector_payload([row], [_cache(row)])) == []


# -- lexical --------------------------------------------------------------------


def test_lexical_flags_missing_tsv():
    findings = _findings_fail(audit_lexical([_row(tsv_present=False)]))
    assert len(findings) == 1
    assert findings[0].check == "lexical"
    assert audit_lexical([_row()]) == []


# -- document status consistency ------------------------------------------------


def test_document_status_flags_unadvanced_indexed_document():
    row = _row(embed_status="embedded")
    findings = _findings_fail(audit_document_status([row], [_doc(1, status="embedding")]))
    assert any("indexed" in f.detail for f in findings)


def test_document_status_flags_indexed_with_pending_chunks():
    row = _row(embed_status="pending")
    findings = _findings_fail(audit_document_status([row], [_doc(1, status="indexed")]))
    assert len(findings) == 1


def test_document_status_clean_passes():
    assert _findings_fail(audit_document_status([_row()], [_doc(1, status="indexed")])) == []


# -- reingestion ---------------------------------------------------------------


def _quota(**overrides) -> report_quota.QuotaReport:
    fields: dict = dict(
        first_run_sends=1,
        reingestion_sends=0,
        ledger_entries=1,
        ledger_passed=1,
        ledger_outcomes={"passed": 1},
        total_tokens=3,
        embedded_chunks=1,
        reingestion_cache_hits=1,
    )
    fields.update(overrides)
    return report_quota.QuotaReport(**fields)


def test_reingestion_nonzero_calls_fail():
    findings = _findings_fail(audit_reingestion(_quota(reingestion_sends=2)))
    assert len(findings) == 1
    assert findings[0].check == "reingestion"
    assert audit_reingestion(_quota()) == []


def test_reingestion_ledger_mismatch_fails():
    findings = _findings_fail(audit_reingestion(_quota(ledger_passed=5, first_run_sends=1)))
    assert any(f.check == "reingestion" for f in findings)


# -- run_audit assembly ----------------------------------------------------------


def test_run_audit_reports_every_violation_at_once():
    row = _row(embed_text="x" * (LIMITS.safe_max_chars_per_input + 1), block_links=(), tsv_present=False)
    report = run_audit(
        rows=[row],
        blocks=[_block(101)],
        documents=[_doc(1, status="embedding")],
        cache_rows=[],
        limits=LIMITS,
        counter=COUNTER,
        reingestion_sends=None,
    )
    checks = {f.check for f in report.failures}
    assert {"limits", "provenance", "lexical", "document_status"} <= checks
    assert not report.ok


# -- extended chunk planner (tables + charts) -------------------------------------


LARGE_TABLE = "\n".join(
    ["| A | B |", "| --- | --- |"] + [f"| r{i}a | r{i}b {'filler ' * 30}{i} |" for i in range(60)]
)
SMALL_TABLE = "\\begin{tabular}{ll}\\thead{A}&\\thead{B}\\\\ r1 & r2\\\\\\end{tabular}"
CHART_TEXT = (
    "Sales by modality\n\n"
    '<chart type="bar">\nbind: x ~ y\n| m | n |\n| --- | --- |\n| a | 1 |\n| b | 2 |\n</chart>'
)


def _seeded_repo():
    from tests.test_embedding_cache import InMemoryChunkRepo

    repo = InMemoryChunkRepo()
    repo.block_rows = [
        (1, 1, 1, 0, "Section-header", "**Report**", None, None, None, None),
        (2, 1, 1, 1, "Text", "plain text block", None, None, None, None),
        (3, 1, 1, 2, "Table", SMALL_TABLE, None, None, None, None),
        (4, 1, 1, 3, "Table", LARGE_TABLE, None, None, None, None),
        (5, 1, 1, 4, "Chart", CHART_TEXT, None, None, None, None),
    ]
    return repo


def test_planner_routes_tables_charts_and_builds_links():
    from apps.worker.tasks.embed import plan_chunk_inputs

    repo = _seeded_repo()
    items, links = plan_chunk_inputs(repo=repo, document_id=1)

    by_id = {item.chunk_id: item for item in items}
    # Text chunk keeps section path handling.
    text_item = by_id["chunk-0000"]
    assert text_item.chunk_type == "text"
    assert text_item.section_path == "Report"
    assert text_item.embed_text.startswith("Report\n\n")
    # Small table: one part with rendered HTML.
    small = by_id["table-part-3-0"]
    assert small.chunk_type == "table"
    assert small.html.startswith("<table>")
    assert "r1 | r2" in small.text
    assert small.block_ids == [3]
    # Large table: multiple parts, header repeated, continuation chain.
    big_parts = sorted(cid for cid in by_id if cid.startswith("table-part-4-"))
    assert len(big_parts) >= 2
    for part_id in big_parts:
        assert "<th>A</th>" in by_id[part_id].html
    first_big, second_big = big_parts[0], big_parts[1]
    assert (second_big, first_big) in links
    # Chart: one chunk with type + bind + data retained.
    chart = by_id["chart-5"]
    assert chart.chunk_type == "chart"
    assert "bind: x ~ y" in chart.text
    assert chart.block_ids == [5]


def test_planner_default_call_returns_items_only():
    from apps.worker.tasks.embed import chunk_inputs_for_document

    repo = _seeded_repo()
    items = chunk_inputs_for_document(repo=repo, document_id=1)
    assert isinstance(items, list)
    assert all(hasattr(item, "chunk_id") for item in items)


def test_run_embedding_applies_continuation_links():
    from apps.worker.tasks.embed import plan_chunk_inputs, run_embedding
    from tests.test_embedding_cache import StubGateway

    repo = _seeded_repo()
    items, links = plan_chunk_inputs(repo=repo, document_id=1)
    summary = run_embedding(
        repo=repo, gateway=StubGateway(), document_id=1, items=items, continuation_links=links
    )
    assert summary["failed"] == 0
    rows = {row.chunk_id: row for row in repo.list_chunks(document_id=1)}
    big_parts = sorted(cid for cid in rows if cid.startswith("table-part-4-"))
    for prev, cur in zip(big_parts, big_parts[1:]):
        assert rows[cur].continues_from == rows[prev].id
    # Text chunk has no continuation.
    assert rows["chunk-0000"].continues_from is None


def test_run_embedding_without_links_keeps_prior_behavior():
    from apps.worker.tasks.embed import run_embedding
    from tests.test_embedding_cache import InMemoryChunkRepo, StubGateway, make_items

    repo = InMemoryChunkRepo()
    summary = run_embedding(repo=repo, gateway=StubGateway(), document_id=1, items=make_items(3))
    assert summary["embedded"] == 3
    assert all(row.continues_from is None for row in repo.list_chunks(document_id=1))


# -- quota report ------------------------------------------------------------------


def _entry(outcome: str = "passed", **kw) -> LedgerEntry:
    fields: dict = dict(
        timestamp="2026-12-15T00:00:00.000Z",
        role="embed",
        model=MODEL,
        outcome=outcome,
        status_code=200 if outcome == "passed" else None,
        latency_ms=1.0,
        retry_count=0,
        usage={"total_tokens": 3} if outcome == "passed" else None,
        rate_limit_headers={},
    )
    fields.update(kw)
    return LedgerEntry(**fields)


def test_reconcile_quota_counts_ledger_and_tokens():
    entries = [_entry(), _entry(outcome="cache_hit", usage=None)]
    report = report_quota.reconcile_quota(
        entries, first_run_sends=1, reingestion_sends=0, reingestion_cache_hits=5, embedded_chunks=6
    )
    assert report.ledger_passed == 1
    assert report.ledger_outcomes == {"passed": 1, "cache_hit": 1}
    assert report.total_tokens == 3
    assert report.ok


def test_reconcile_quota_flags_nonzero_reingestion():
    report = report_quota.reconcile_quota(
        [_entry()], first_run_sends=1, reingestion_sends=3, reingestion_cache_hits=0, embedded_chunks=0
    )
    assert not report.ok


def test_write_quota_markdown(tmp_path):
    report = _quota()
    path = tmp_path / "quota_usage.md"
    report_quota.write_quota_markdown(report, path, title="P2-T08 quota", notes=["offline deterministic sender"])
    text = path.read_text(encoding="utf-8")
    assert "P2-T08 quota" in text
    assert "offline deterministic sender" in text


# -- PostgreSQL-gated: committed audit CLI exit codes ------------------------------


@pytest.mark.skipif(not PG_DSN, reason="CITTERAG_PG_DSN not set")
def test_audit_cli_passes_clean_and_fails_on_unmapped_provenance():
    import subprocess
    import sys

    import psycopg

    from apps.api.db import migrate

    migrate.up(PG_DSN)
    ids: dict[str, int] = {}
    try:
        with psycopg.connect(PG_DSN) as conn:
            ids["user"] = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, 'x') RETURNING id",
                ("audit-cli@test.local",),
            ).fetchone()[0]
            ids["collection"] = conn.execute(
                "INSERT INTO collections (user_id, name) VALUES (%s, 'Audit CLI') RETURNING id",
                (ids["user"],),
            ).fetchone()[0]
            ids["document"] = conn.execute(
                "INSERT INTO documents (collection_id, filename, sha256, status) "
                "VALUES (%s, 'audit.md', %s, 'indexed') RETURNING id",
                (ids["collection"], "a" * 64),
            ).fetchone()[0]
            ids["page"] = conn.execute(
                "INSERT INTO pages (document_id, page_no, parse_status) VALUES (%s, 1, 'done') RETURNING id",
                (ids["document"],),
            ).fetchone()[0]
            ids["block"] = conn.execute(
                "INSERT INTO blocks (page_id, order_idx, class, text, bbox_norm, bbox_px, bbox_pdf) "
                "VALUES (%s, 0, 'Text', 'alpha beta gamma', '{}', '{}', '{}') RETURNING id",
                (ids["page"],),
            ).fetchone()[0]
            digest = sha256_text(normalize_embed_text("alpha beta gamma"))
            from apps.worker.tasks.embed import vector_ref_for

            ref = vector_ref_for(MODEL, digest, ids["document"], "chunk-0000")
            ids["digest"] = digest
            ids["chunk"] = conn.execute(
                "INSERT INTO chunks (document_id, chunk_id, chunk_type, text, embed_text, "
                "token_count, page_start, page_end, embed_sha256, embed_model, vector_dim, "
                "vector_ref, embed_status) "
                "VALUES (%s, 'chunk-0000', 'text', 'alpha beta gamma', 'alpha beta gamma', "
                "3, 1, 1, %s, %s, 8, %s, 'embedded') RETURNING id",
                (ids["document"], digest, MODEL, ref),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO chunk_blocks (chunk_id, block_id, order_idx) VALUES (%s, %s, 0)",
                (ids["chunk"], ids["block"]),
            )
            conn.execute(
                "INSERT INTO embed_cache (text_sha256, model, vector_dim, vector_ref, vector) "
                "VALUES (%s, %s, 8, %s, %s::jsonb)",
                (digest, MODEL, ref, json.dumps([0.1] * 8)),
            )
            conn.commit()

        doc = str(ids["document"])
        cli = [sys.executable, "-m", "packages.eval.audit_index", "--dsn", PG_DSN, "--documents", doc]
        clean = subprocess.run(cli, cwd=REPO_ROOT, capture_output=True, text=True)
        assert clean.returncode == 0, clean.stdout + clean.stderr

        with psycopg.connect(PG_DSN) as conn:
            with conn.transaction():
                conn.execute("DELETE FROM chunk_blocks WHERE chunk_id = %s", (ids["chunk"],))
        corrupt = subprocess.run(cli, cwd=REPO_ROOT, capture_output=True, text=True)
        assert corrupt.returncode == 1
        assert "provenance" in corrupt.stdout

        with psycopg.connect(PG_DSN) as conn:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO chunk_blocks (chunk_id, block_id, order_idx) VALUES (%s, %s, 0)",
                    (ids["chunk"], ids["block"]),
                )
        restored = subprocess.run(cli, cwd=REPO_ROOT, capture_output=True, text=True)
        assert restored.returncode == 0, restored.stdout + restored.stderr
    finally:
        with psycopg.connect(PG_DSN) as conn:
            with conn.transaction():
                if "chunk" in ids:
                    conn.execute("DELETE FROM chunk_blocks WHERE chunk_id = %s", (ids["chunk"],))
                    conn.execute("DELETE FROM chunks WHERE id = %s", (ids["chunk"],))
                if "digest" in ids:
                    conn.execute("DELETE FROM embed_cache WHERE text_sha256 = %s", (ids["digest"],))
                for key, table in (("block", "blocks"), ("page", "pages"), ("document", "documents")):
                    if key in ids:
                        conn.execute(f"DELETE FROM {table} WHERE id = %s", (ids[key],))
                if "collection" in ids:
                    conn.execute("DELETE FROM collections WHERE id = %s", (ids["collection"],))
                if "user" in ids:
                    conn.execute("DELETE FROM users WHERE id = %s", (ids["user"],))
        migrate.down(PG_DSN, all=True)
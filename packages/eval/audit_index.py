"""P2-T08: committed index audit CLI — provenance, limits, duplicates, payloads.

Audits the persisted index state (PostgreSQL `chunks` / `chunk_blocks` /
`blocks` / `documents` / `embed_cache`) against every P2 acceptance rule:

- **limits** — every chunk's actual embedding input (`embed_text`, section
  path included) stays within the frozen measured character cap
  (``config/chunking.yaml``, D-P0-04); no token ceiling is assumed.
- **provenance** — every chunk maps to ordered source blocks of the *same
  document*, pages cover the linked blocks, every linked block carries a
  bbox, and every `continues_from` link points at an earlier chunk of the
  same document (P2-T01/T03, D-F05).
- **duplicates** — no duplicate `(document_id, chunk_id)` rows, no vector
  reference shared by two chunk rows (a shared ref means one chunk would
  silently overwrite the other in the store; refs are per-chunk, so identical
  text no longer produces one), no duplicate cache keys.
- **vector payload** — embedded chunks carry the full cache identity
  (`embed_sha256` of the normalized embed text AND `embed_model`, D-F09),
  the deterministic per-chunk `vector_ref` uuid5 of
  (model, embed identity, document_id, chunk_id) (D-P0-03), and a matching
  `embed_cache` row with consistent dimension; unreferenced cache rows are
  warnings (they may belong to other collections' history).
- **lexical** — every chunk has a populated `tsv` (migration 0005 trigger).
- **document status** — a document whose chunks are all embedded has
  advanced to `indexed`; an `indexed` document has no pending/failed chunks.
- **reingestion** — identical reingestion spends zero embedding calls and
  the ledger `passed` count reconciles with the gateway send count.

The CLI (``python -m packages.eval.audit_index --dsn $CITTERAG_PG_DSN``)
exits 1 on any FAIL finding, so a corrupted index can never pass silently.
Pure check functions take injected row records and are unit-tested offline;
psycopg is imported lazily only by the loader/CLI.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apps.worker.tasks.embed import normalize_embed_text, sha256_text, vector_ref_for
from packages.chunking.limits import ChunkLimits, check_embed_input, load_limits

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LIMITS_CONFIG = REPO_ROOT / "config" / "chunking.yaml"


@dataclass(frozen=True)
class AuditFinding:
    """One audit result; level FAIL breaks the audit, WARN informs only."""

    check: str
    detail: str
    level: str = "FAIL"


@dataclass(frozen=True)
class AuditReport:
    findings: tuple[AuditFinding, ...] = ()

    @property
    def failures(self) -> list[AuditFinding]:
        return [f for f in self.findings if f.level == "FAIL"]

    @property
    def ok(self) -> bool:
        return not self.failures


@dataclass(frozen=True)
class ChunkAuditRow:
    id: int
    document_id: int
    chunk_id: str
    chunk_type: str
    text: str
    embed_text: str
    token_count: int
    section_path: str | None
    page_start: int
    page_end: int
    continues_from: int | None
    html: str | None
    embed_sha256: str | None
    embed_model: str | None
    vector_dim: int | None
    vector_ref: str | None
    embed_status: str
    tsv_present: bool
    block_links: tuple[tuple[int, int], ...] = ()  # (block_id, order_idx)


@dataclass(frozen=True)
class BlockAuditRow:
    id: int
    document_id: int
    page_no: int
    has_bbox: bool


@dataclass(frozen=True)
class DocumentAuditRow:
    id: int
    status: str


@dataclass(frozen=True)
class CacheAuditRow:
    text_sha256: str
    model: str
    vector_dim: int
    vector_ref: str
    vector_len: int


# -- checks ---------------------------------------------------------------------


def audit_limits(
    rows: Sequence[ChunkAuditRow], limits: ChunkLimits, counter: Any
) -> list[AuditFinding]:
    """FAIL when a chunk's embedding input exceeds the frozen safe maximum."""

    findings: list[AuditFinding] = []
    for row in rows:
        check = check_embed_input(row.embed_text, limits, counter)
        if not check.ok:
            findings.append(
                AuditFinding(
                    "limits",
                    f"chunk {row.chunk_id} (document {row.document_id}): " + "; ".join(check.violations),
                )
            )
    return findings


def audit_provenance(
    rows: Sequence[ChunkAuditRow], blocks: Sequence[BlockAuditRow]
) -> list[AuditFinding]:
    """FAIL on unmapped provenance, cross-document links, missing bboxes,
    page-range mismatches, and invalid continuation links."""

    findings: list[AuditFinding] = []
    blocks_by_id = {b.id: b for b in blocks}
    ids_by_doc: dict[int, set[int]] = {}
    for row in rows:
        ids_by_doc.setdefault(row.document_id, set()).add(row.id)

    for row in rows:
        if not row.block_links:
            findings.append(
                AuditFinding(
                    "provenance",
                    f"chunk {row.chunk_id} (document {row.document_id}) has no source block mapping",
                )
            )
            continue
        pages: list[int] = []
        for block_id, _order in row.block_links:
            block = blocks_by_id.get(block_id)
            if block is None or block.document_id != row.document_id:
                findings.append(
                    AuditFinding(
                        "provenance",
                        f"chunk {row.chunk_id} (document {row.document_id}) links block {block_id} "
                        "which is unmapped or belongs to another document",
                    )
                )
                continue
            if not block.has_bbox:
                findings.append(
                    AuditFinding(
                        "provenance",
                        f"chunk {row.chunk_id} links block {block_id} without any bbox "
                        "(provenance must be drawable on the source page)",
                    )
                )
            pages.append(block.page_no)
        if pages and not (min(pages) <= row.page_start and row.page_end <= max(pages)):
            findings.append(
                AuditFinding(
                    "provenance",
                    f"chunk {row.chunk_id} page range {row.page_start}-{row.page_end} does not cover "
                    f"linked block pages {min(pages)}-{max(pages)}",
                )
            )
        if row.continues_from is not None:
            target = row.continues_from
            if target not in ids_by_doc.get(row.document_id, set()):
                findings.append(
                    AuditFinding(
                        "provenance",
                        f"chunk {row.chunk_id} continues_from {target} which is not a chunk of "
                        "the same document",
                    )
                )
            elif target >= row.id:
                findings.append(
                    AuditFinding(
                        "provenance",
                        f"chunk {row.chunk_id} continues_from {target} which is not strictly earlier",
                    )
                )
    return findings


def audit_duplicates(
    rows: Sequence[ChunkAuditRow], cache_rows: Sequence[CacheAuditRow]
) -> list[AuditFinding]:
    """FAIL on duplicate chunk rows, shared vector refs (within or across
    documents), and duplicate cache keys."""

    findings: list[AuditFinding] = []
    seen_chunks: set[tuple[int, str]] = set()
    for row in rows:
        key = (row.document_id, row.chunk_id)
        if key in seen_chunks:
            findings.append(
                AuditFinding("duplicates", f"duplicate chunk row for {key[1]} in document {key[0]}")
            )
        seen_chunks.add(key)
    ref_owners: dict[str, list[tuple[int, str]]] = {}
    for row in rows:
        if row.vector_ref:
            ref_owners.setdefault(row.vector_ref, []).append((row.document_id, row.chunk_id))
    for ref, owners in sorted(ref_owners.items()):
        if len(owners) > 1:
            docs = sorted({doc_id for doc_id, _ in owners})
            scope = "cross-document" if len(docs) > 1 else "within one document"
            where = ", ".join(f"document {doc_id} chunk {chunk_id}" for doc_id, chunk_id in owners)
            findings.append(
                AuditFinding(
                    "duplicates",
                    f"vector_ref {ref} is shared {scope} by {where}; the vector store keys "
                    "points by ref, so one chunk would silently overwrite the other",
                )
            )
    seen_cache: set[tuple[str, str]] = set()
    for entry in cache_rows:
        key = (entry.text_sha256, entry.model)
        if key in seen_cache:
            findings.append(AuditFinding("duplicates", f"duplicate cache row for key {key}"))
        seen_cache.add(key)
    return findings


def audit_vector_payload(
    rows: Sequence[ChunkAuditRow], cache_rows: Sequence[CacheAuditRow]
) -> list[AuditFinding]:
    """FAIL on broken cache/vector identity; WARN on unreferenced cache rows."""

    findings: list[AuditFinding] = []
    cache_by_key = {(e.text_sha256, e.model): e for e in cache_rows}
    referenced: set[tuple[str, str]] = set()
    for row in rows:
        if row.embed_status != "embedded":
            continue
        missing = [
            name
            for name, value in (
                ("embed_sha256", row.embed_sha256),
                ("embed_model", row.embed_model),
                ("vector_dim", row.vector_dim),
                ("vector_ref", row.vector_ref),
            )
            if value is None
        ]
        if missing:
            findings.append(
                AuditFinding(
                    "vector_payload",
                    f"chunk {row.chunk_id} (document {row.document_id}) is embedded but missing "
                    + ", ".join(missing),
                )
            )
            continue
        expected_sha = sha256_text(normalize_embed_text(row.embed_text))
        if row.embed_sha256 != expected_sha:
            findings.append(
                AuditFinding(
                    "vector_payload",
                    f"chunk {row.chunk_id}: embed_sha256 does not match the normalized embed text",
                )
            )
        expected_ref = vector_ref_for(
            str(row.embed_model), str(row.embed_sha256), int(row.document_id), str(row.chunk_id)
        )
        if row.vector_ref != expected_ref:
            findings.append(
                AuditFinding(
                    "vector_payload",
                    f"chunk {row.chunk_id}: vector_ref {row.vector_ref} is not the deterministic "
                    "per-chunk uuid5 of (model, embed_sha256, document_id, chunk_id)",
                )
            )
        key = (row.embed_sha256, row.embed_model)
        referenced.add(key)
        entry = cache_by_key.get(key)
        if entry is None:
            findings.append(
                AuditFinding(
                    "vector_payload",
                    f"chunk {row.chunk_id}: no embed_cache row for ({row.embed_sha256[:12]}…, "
                    f"{row.embed_model}) — vector is missing",
                )
            )
            continue
        if entry.vector_dim != row.vector_dim or entry.vector_len != row.vector_dim:
            findings.append(
                AuditFinding(
                    "vector_payload",
                    f"chunk {row.chunk_id}: cache dimension {entry.vector_dim}/{entry.vector_len} "
                    f"differs from chunk vector_dim {row.vector_dim}",
                )
            )
        # NOTE: the cache row's vector_ref is the FIRST writer's per-chunk ref
        # (embed_cache is keyed by text+model, shared across identical texts);
        # it deliberately does not have to equal every chunk's own ref. Chunk
        # refs are validated against the per-chunk formula above.
    for key in sorted(set(cache_by_key) - referenced):
        findings.append(
            AuditFinding(
                "vector_payload",
                f"cache row ({key[0][:12]}…, {key[1]}) is not referenced by any audited embedded chunk",
                level="WARN",
            )
        )
    return findings


def audit_lexical(rows: Sequence[ChunkAuditRow]) -> list[AuditFinding]:
    """FAIL when a chunk has no populated tsvector (migration 0005 trigger)."""

    findings: list[AuditFinding] = []
    for row in rows:
        if not row.tsv_present:
            findings.append(
                AuditFinding(
                    "lexical",
                    f"chunk {row.chunk_id} (document {row.document_id}) has no populated tsv",
                )
            )
    return findings


def audit_document_status(
    rows: Sequence[ChunkAuditRow], documents: Sequence[DocumentAuditRow]
) -> list[AuditFinding]:
    """FAIL when indexed documents and chunk embed states disagree."""

    findings: list[AuditFinding] = []
    status_by_id = {d.id: d.status for d in documents}
    chunks_by_doc: dict[int, list[ChunkAuditRow]] = {}
    for row in rows:
        chunks_by_doc.setdefault(row.document_id, []).append(row)
    for document_id, doc_rows in sorted(chunks_by_doc.items()):
        status = status_by_id.get(document_id)
        if status is None:
            continue
        all_embedded = all(r.embed_status == "embedded" for r in doc_rows)
        if all_embedded and status != "indexed":
            findings.append(
                AuditFinding(
                    "document_status",
                    f"document {document_id}: all chunks embedded but status is '{status}', "
                    "expected 'indexed'",
                )
            )
        if status == "indexed" and not all_embedded:
            bad = sorted({r.embed_status for r in doc_rows if r.embed_status != "embedded"})
            findings.append(
                AuditFinding(
                    "document_status",
                    f"document {document_id}: status is 'indexed' but chunks are {bad}",
                )
            )
    return findings


def audit_reingestion(quota_report: Any) -> list[AuditFinding]:
    """FAIL on nonzero embedding calls during identical reingestion, or when
    the ledger passed count does not reconcile with the gateway send count."""

    findings: list[AuditFinding] = []
    if quota_report.reingestion_sends != 0:
        findings.append(
            AuditFinding(
                "reingestion",
                f"identical reingestion spent {quota_report.reingestion_sends} embedding calls; "
                "the cache must absorb all of them",
            )
        )
    if quota_report.ledger_passed != quota_report.first_run_sends:
        findings.append(
            AuditFinding(
                "reingestion",
                f"ledger passed count {quota_report.ledger_passed} does not reconcile with "
                f"gateway sends {quota_report.first_run_sends}",
            )
        )
    return findings


# -- assembly + loading ----------------------------------------------------------


def run_audit(
    *,
    rows: Sequence[ChunkAuditRow],
    blocks: Sequence[BlockAuditRow],
    documents: Sequence[DocumentAuditRow],
    cache_rows: Sequence[CacheAuditRow],
    limits: ChunkLimits | None = None,
    counter: Any = None,
    reingestion_sends: int | None = None,
    quota_report: Any = None,
) -> AuditReport:
    """Run every check and collect the findings into one report."""

    if limits is None:
        limits = load_limits(DEFAULT_LIMITS_CONFIG)
    if counter is None:
        from packages.chunking.tokenizer import WhitespaceProxyCounter

        counter = WhitespaceProxyCounter()
    findings: list[AuditFinding] = []
    findings.extend(audit_limits(rows, limits, counter))
    findings.extend(audit_provenance(rows, blocks))
    findings.extend(audit_duplicates(rows, cache_rows))
    findings.extend(audit_vector_payload(rows, cache_rows))
    findings.extend(audit_lexical(rows))
    findings.extend(audit_document_status(rows, documents))
    report = quota_report
    if report is None and reingestion_sends is not None:
        report = _SimpleQuota(reingestion_sends=reingestion_sends)
    if report is not None:
        findings.extend(audit_reingestion(report))
    return AuditReport(findings=tuple(findings))


@dataclass(frozen=True)
class _SimpleQuota:
    """Duck-typed quota stand-in when only the reingestion send count is known."""

    reingestion_sends: int
    first_run_sends: int = 0
    ledger_passed: int = 0


def load_audit_rows(
    dsn: str, document_ids: Sequence[int] | None = None
) -> tuple[list[ChunkAuditRow], list[BlockAuditRow], list[DocumentAuditRow], list[CacheAuditRow]]:
    """Load every audit record from PostgreSQL (psycopg imported lazily)."""

    import psycopg

    scope = ""
    params: tuple = ()
    if document_ids:
        scope = "WHERE document_id = ANY(%s)"
        params = (list(document_ids),)
    with psycopg.connect(dsn) as conn:
        chunk_rows = conn.execute(
            "SELECT c.id, c.document_id, c.chunk_id, c.chunk_type, c.text, c.embed_text, "
            "c.token_count, c.section_path, c.page_start, c.page_end, c.continues_from, c.html, "
            "c.embed_sha256, c.embed_model, c.vector_dim, c.vector_ref, c.embed_status, "
            "c.tsv IS NOT NULL "
            f"FROM chunks c {scope} ORDER BY c.id",
            params,
        ).fetchall()
        link_rows = conn.execute(
            "SELECT cb.chunk_id, cb.block_id, cb.order_idx FROM chunk_blocks cb "
            "JOIN chunks c ON c.id = cb.chunk_id "
            + ("WHERE c.document_id = ANY(%s) " if document_ids else "")
            + "ORDER BY cb.chunk_id, cb.order_idx",
            params,
        ).fetchall()
        block_rows = conn.execute(
            "SELECT b.id, p.document_id, p.page_no, "
            "(b.bbox_norm IS NOT NULL OR b.bbox_px IS NOT NULL OR b.bbox_pdf IS NOT NULL) "
            "FROM blocks b JOIN pages p ON p.id = b.page_id "
            + ("WHERE p.document_id = ANY(%s) " if document_ids else "")
            + "ORDER BY b.id",
            params,
        ).fetchall()
        document_rows = conn.execute(
            "SELECT id, status FROM documents "
            + ("WHERE id = ANY(%s) " if document_ids else "")
            + "ORDER BY id",
            params,
        ).fetchall()
        cache = conn.execute(
            "SELECT text_sha256, model, vector_dim, vector_ref, "
            "jsonb_array_length(COALESCE(vector, '[]'::jsonb)) FROM embed_cache ORDER BY text_sha256"
        ).fetchall()

    links_by_chunk: dict[int, list[tuple[int, int]]] = {}
    for chunk_pk, block_id, _order in link_rows:
        links_by_chunk.setdefault(chunk_pk, []).append((block_id, _order))
    rows = [
        ChunkAuditRow(
            id=r[0], document_id=r[1], chunk_id=r[2], chunk_type=r[3], text=r[4], embed_text=r[5],
            token_count=r[6], section_path=r[7], page_start=r[8], page_end=r[9],
            continues_from=r[10], html=r[11], embed_sha256=r[12], embed_model=r[13],
            vector_dim=r[14], vector_ref=r[15], embed_status=r[16], tsv_present=bool(r[17]),
            block_links=tuple(links_by_chunk.get(r[0], [])),
        )
        for r in chunk_rows
    ]
    blocks_out = [
        BlockAuditRow(id=r[0], document_id=r[1], page_no=r[2], has_bbox=bool(r[3])) for r in block_rows
    ]
    documents_out = [DocumentAuditRow(id=r[0], status=r[1]) for r in document_rows]
    cache_out = [
        CacheAuditRow(
            text_sha256=r[0], model=r[1], vector_dim=int(r[2]), vector_ref=r[3], vector_len=int(r[4])
        )
        for r in cache
    ]
    return rows, blocks_out, documents_out, cache_out


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: audit a PostgreSQL index; exit 1 on any FAIL finding."""

    parser = argparse.ArgumentParser(prog="packages.eval.audit_index", description=__doc__.splitlines()[0])
    parser.add_argument("--dsn", required=True, help="PostgreSQL DSN (CITTERAG_PG_DSN)")
    parser.add_argument("--documents", default="", help="comma-separated document ids (default: all)")
    parser.add_argument(
        "--reingestion-sends",
        type=int,
        default=None,
        help="embedding calls spent by the identical reingestion (from report_quota); omit to skip",
    )
    args = parser.parse_args(argv)
    document_ids = [int(part) for part in args.documents.split(",") if part.strip()] or None

    rows, blocks, documents, cache_rows = load_audit_rows(args.dsn, document_ids)
    report = run_audit(
        rows=rows, blocks=blocks, documents=documents, cache_rows=cache_rows,
        reingestion_sends=args.reingestion_sends,
    )
    print(f"audited {len(rows)} chunk rows, {len(blocks)} blocks, {len(documents)} documents, "
          f"{len(cache_rows)} cache rows")
    if not report.findings:
        print("no findings")
    for finding in report.findings:
        print(f"[{finding.level}] {finding.check}: {finding.detail}")
    verdict = "AUDIT PASS" if report.ok else "AUDIT FAIL"
    print(f"{verdict} — {len(report.failures)} failure(s), "
          f"{len(report.findings) - len(report.failures)} warning(s)")
    return 0 if report.ok else 1


__all__ = [
    "AuditFinding",
    "AuditReport",
    "BlockAuditRow",
    "CacheAuditRow",
    "ChunkAuditRow",
    "DocumentAuditRow",
    "audit_duplicates",
    "audit_document_status",
    "audit_lexical",
    "audit_limits",
    "audit_provenance",
    "audit_reingestion",
    "audit_vector_payload",
    "load_audit_rows",
    "main",
    "run_audit",
]

if __name__ == "__main__":
    raise SystemExit(main())
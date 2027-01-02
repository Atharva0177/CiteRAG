"""Chunk-rework driver tests — offline, zero hosted calls, zero infra."""
from __future__ import annotations

import yaml

from scripts import reingest_gold as driver


def test_chunk_max_token_constant_is_250():
    assert driver.CHUNK_MAX_TOKENS == 250
    assert driver.OVERLAP_RATIO == 0.12


def test_chunking_yaml_agrees_with_driver_constant():
    raw = yaml.safe_load(
        (driver.REPO_ROOT / "config" / "chunking.yaml").read_text(encoding="utf-8")
    )
    assert raw["limits"]["chunk_max_tokens"] == driver.CHUNK_MAX_TOKENS


def test_build_chunk_config_uses_fact_level_size(tmp_path):
    config = driver.build_chunk_config()
    assert config.max_tokens == 250
    assert config.min_tokens == 150
    assert config.overlap_ratio == 0.12


def test_reset_sql_truncates_child_tables_with_identity_restart():
    collapsed = " ".join(driver.RESET_SQL.split())
    assert "TRUNCATE chunk_blocks, chunks, blocks RESTART IDENTITY;" in collapsed


def test_reset_sql_never_touches_pages_or_documents_rows():
    truncated = driver.RESET_SQL.split(";")[0]
    assert "pages" not in truncated
    assert "documents" not in truncated
    assert "UPDATE pages SET parse_status" in driver.RESET_SQL
    assert "UPDATE documents SET status" in driver.RESET_SQL


def test_reset_refuses_without_backup(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setattr(driver, "BACKUP_SQL", tmp_path / "missing.sql")
    with pytest.raises(SystemExit, match="backup"):
        driver.phase_reset("postgresql://unused@invalid/db")


def test_normalized_text_hash_ignores_whitespace_only():
    assert driver.normalized_text_hash("a  b\tc\nd") == driver.normalized_text_hash("a b c d")
    assert driver.normalized_text_hash("a b") != driver.normalized_text_hash("a c")


def test_parse_diff_report_clean_when_identical():
    rows = [(1, 0, "Text", "hello world"), (1, 1, "Title", "Handbook")]
    report = driver.parse_diff_report(rows, list(rows))
    assert report["clean"] is True
    assert report["documents"]["1"]["expected_blocks"] == 2
    assert report["documents"]["1"]["actual_blocks"] == 2


class _FakeRepo:
    """list_document_blocks + upsert recording; rows match plan_chunk_inputs shape."""

    def __init__(self, rows):
        self._rows = rows
        self.upserted: list[tuple[int, list]] = []
        self.linked: list[tuple[int, list]] = []

    def list_document_blocks(self, *, document_id):
        assert document_id == 7
        return self._rows

    def upsert_chunks(self, *, document_id, items):
        self.upserted.append((document_id, list(items)))
        return []

    def link_continuations(self, *, document_id, links):
        self.linked.append((document_id, list(links)))


def _fixture_blocks(n=8, reps=12):
    # 8 text blocks x 60 words ~ 480 tokens total => >= 2 chunks at max 250.
    return [
        (100 + i, 1, 1, i, "Text",
         (f"sentence about policy number {i}. ") * reps,
         None, None, None, None)
        for i in range(n)
    ]


def test_chunk_document_produces_fact_level_chunks():
    from packages.chunking.models import ChunkingConfig

    config = ChunkingConfig(min_tokens=150, max_tokens=250, overlap_ratio=0.12, counter=None)
    repo = _FakeRepo(_fixture_blocks())
    items, links = driver.chunk_document(repo, document_id=7, config=config)
    assert len(items) >= 2
    assert all(item.token_count <= 250 for item in items)
    assert links == []  # no table blocks in the fixture


def test_recreate_collection_issues_delete_then_ensure():
    calls: list[tuple[str, str]] = []

    class _FakeStore:
        def ensure_collection(self, collection):
            calls.append(("ensure", collection))

    def _delete(url):
        calls.append(("delete", url))
        return 200

    driver.recreate_collection(
        "http://fake:6333", "citerag_gold_chunks",
        store_factory=lambda url, **kw: _FakeStore(), delete=_delete,
    )
    assert calls == [
        ("delete", "http://fake:6333/collections/citerag_gold_chunks"),
        ("ensure", "citerag_gold_chunks"),
    ]


def test_local_only_gateway_refuses_hosted_roles():
    import pytest

    gateway = driver.LocalOnlyGateway()
    with pytest.raises(AssertionError):
        gateway.call("answer", {})
    with pytest.raises(AssertionError):
        gateway.call("verify", {})


def test_phase_chunk_deletes_then_upserts():
    calls: list[str] = []

    class _Conn:
        def execute(self, sql, params=None):
            calls.append(" ".join(sql.split())[:40])
            return self

        def commit(self):
            calls.append("commit")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _connect(dsn):
        return _Conn()

    class _RecordingRepo(_FakeRepo):
        def upsert_chunks(self, *, document_id, items):
            calls.append(f"upsert doc {document_id} items {len(items)}")
            return super().upsert_chunks(document_id=document_id, items=items)

    repo = _RecordingRepo([])

    def _chunker(r, document_id, config=None):
        calls.append("chunk")
        return ([object()], [])

    driver.phase_chunk("postgresql://fake", doc_ids=[7], connect=_connect,
                       chunker=_chunker, repo=repo)
    assert any(c.startswith("DELETE FROM chunk_blocks") for c in calls)
    assert any(c.startswith("DELETE FROM chunks ") for c in calls)
    delete_idx = next(i for i, c in enumerate(calls)
                      if c.startswith("DELETE FROM chunk_blocks"))
    chunk_idx = calls.index("chunk")
    upsert_idx = next(i for i, c in enumerate(calls) if c.startswith("upsert doc 7"))
    assert delete_idx < chunk_idx < upsert_idx


def test_parse_diff_report_detects_count_and_content_delta():
    expected = [(1, 0, "Text", "hello world"), (1, 1, "Title", "Handbook")]
    actual = [(1, 0, "Text", "hello world"), (1, 1, "Title", "Handbook!")]
    report = driver.parse_diff_report(expected, actual)
    assert report["clean"] is False
    assert report["documents"]["1"]["match"] is False
    actual2 = [(1, 0, "Text", "hello world")]
    report2 = driver.parse_diff_report(expected, actual2)
    assert report2["clean"] is False
    assert report2["documents"]["1"]["expected_blocks"] == 2
    assert report2["documents"]["1"]["actual_blocks"] == 1
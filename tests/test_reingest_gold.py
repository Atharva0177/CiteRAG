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
"""Offline contract tests for the P1-T01 schema and migration runner.

Routine tests never touch a database (sockets are blocked in conftest). Tests
that need a real PostgreSQL run only when CITTERAG_PG_DSN is set.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from apps.api.db import migrate
from apps.api.db.models import DOCUMENT_STATES, PAGE_PARSE_STATES, REQUIRED_COLUMNS

MIGRATIONS = Path(migrate.MIGRATIONS_DIR)
# Aggregate every up migration so additive ALTER TABLE columns count too.
UP_SQL = "\n".join(
    path.read_text(encoding="utf-8") for _, path, _ in migrate.list_migrations() if path.is_file()
)
DOWN_SQL = (MIGRATIONS / "0001_initial_down.sql").read_text(encoding="utf-8")
ALL_VERSIONS = [v for v, _, _ in migrate.list_migrations()]
PG_DSN = os.environ.get("CITTERAG_PG_DSN", "")


def _table_block(sql: str, table: str) -> str:
    match = re.search(rf"CREATE TABLE {table} \((.*?)\n\);", sql, re.DOTALL)
    assert match, f"CREATE TABLE {table} missing"
    return match.group(1)


def test_every_prd_table_and_key_column_is_in_ddl():
    for table, columns in REQUIRED_COLUMNS.items():
        block = _table_block(UP_SQL, table)
        for column, _additive in columns:
            # additive columns may arrive via later ALTER TABLE migrations
            found = re.search(rf"^\s*{column}\s+", block, re.MULTILINE) or re.search(
                rf"ALTER TABLE {table} ADD COLUMN {column} ", UP_SQL
            )
            assert found, f"{table}.{column} missing from DDL"


def test_additive_p1_t01_fields_are_in_ddl():
    documents = _table_block(UP_SQL, "documents")
    for column in ("pages_done", "job_id", "trace_id", "error", "updated_at"):
        assert re.search(rf"^\s*{column}\s+", documents, re.MULTILINE), f"documents.{column} missing"
    collections = _table_block(UP_SQL, "collections")
    assert re.search(r"^\s*confidential\s+BOOLEAN", collections, re.MULTILINE)
    pages = _table_block(UP_SQL, "pages")
    assert re.search(r"^\s*retry_count\s+", pages, re.MULTILINE)
    # P1-T03 additive: rendered artifact reference (migration 0002)
    assert re.search(r"ALTER TABLE pages ADD COLUMN artifact_path TEXT", UP_SQL)


def test_legal_state_transitions_are_check_constrained():
    documents = _table_block(UP_SQL, "documents")
    for state in DOCUMENT_STATES:
        assert f"'{state}'" in documents, f"document state {state} missing"
    assert "CHECK" in documents
    pages = _table_block(UP_SQL, "pages")
    for state in PAGE_PARSE_STATES:
        assert f"'{state}'" in pages, f"page parse_status {state} missing"


def test_relational_and_idempotency_constraints():
    assert "REFERENCES users (id) ON DELETE CASCADE" in _table_block(UP_SQL, "collections")
    assert "REFERENCES collections (id) ON DELETE CASCADE" in _table_block(UP_SQL, "documents")
    assert "REFERENCES documents (id) ON DELETE CASCADE" in _table_block(UP_SQL, "pages")
    assert "REFERENCES pages (id) ON DELETE CASCADE" in _table_block(UP_SQL, "blocks")
    # collection-scoped duplicate protection (final semantics stay D-P1-03)
    assert "UNIQUE (collection_id, sha256)" in _table_block(UP_SQL, "documents")
    # page ordering + idempotent recovery
    assert "UNIQUE (document_id, page_no)" in _table_block(UP_SQL, "pages")
    # per-user collection names and per-page block provenance
    assert "UNIQUE (user_id, name)" in _table_block(UP_SQL, "collections")
    assert "UNIQUE (page_id, order_idx)" in _table_block(UP_SQL, "blocks")
    assert "sha256" in _table_block(UP_SQL, "documents") and "CHAR(64)" in _table_block(UP_SQL, "documents")


def test_down_migration_drops_all_tables_in_reverse_order():
    drops = re.findall(r"DROP TABLE IF EXISTS (\w+);", DOWN_SQL)
    assert drops == ["blocks", "pages", "documents", "collections", "users"]


def test_list_migrations_is_ordered_and_paired():
    versions = migrate.list_migrations()
    assert [v for v, _, _ in versions] == sorted(v for v, _, _ in versions)
    assert versions, "no migrations found"
    for version, up_path, down_path in versions:
        assert up_path.is_file()
        assert down_path is not None and down_path.is_file(), f"missing down migration for {version}"


def test_pending_versions_planning():
    available = migrate.list_migrations()
    assert migrate.pending_versions(available, set()) == [v for v, _, _ in available]
    assert migrate.pending_versions(available, {v for v, _, _ in available}) == []
    first = available[0][0]
    assert migrate.pending_versions(available, {first}) == [v for v, _, _ in available if v != first]


def test_conversations_messages_ddl_p3_t01():
    conversations = _table_block(UP_SQL, "conversations")
    messages = _table_block(UP_SQL, "messages")
    # collection ownership + cascade (PRD §8, D-F09)
    assert "REFERENCES collections (id) ON DELETE CASCADE" in conversations
    assert "REFERENCES conversations (id) ON DELETE CASCADE" in messages
    assert re.search(r"^\s*collection_id\s+", conversations, re.MULTILINE)
    # role domain check
    assert re.search(
        r"role\s+TEXT NOT NULL\s+CHECK \(role IN \('user', 'assistant'\)\)", messages
    )
    # original question, rewritten query, JSON audit columns, timestamps
    assert re.search(r"^\s*content\s+TEXT NOT NULL", messages, re.MULTILINE)
    assert re.search(r"^\s*rewritten_query\s+TEXT", messages, re.MULTILINE)
    for column in ("answer_json", "verifier_json", "trace_json"):
        assert re.search(rf"^\s*{column}\s+JSONB", messages, re.MULTILINE), f"messages.{column} missing"
    assert re.search(r"^\s*created_at\s+TIMESTAMPTZ", conversations, re.MULTILINE)
    assert re.search(r"^\s*created_at\s+TIMESTAMPTZ", messages, re.MULTILINE)


def test_conversations_down_migration_drops_in_reverse_order():
    down_path = MIGRATIONS / "0006_conversations_down.sql"
    assert down_path.is_file(), "missing down migration for 0006_conversations"
    drops = re.findall(r"DROP TABLE IF EXISTS (\w+);", down_path.read_text(encoding="utf-8"))
    assert drops == ["messages", "conversations"]


def test_migration_runner_requires_dsn(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit):
        migrate.main(["status"])


@pytest.mark.skipif(not PG_DSN, reason="set CITTERAG_PG_DSN to run against a real empty PostgreSQL")
def test_upgrade_downgrade_on_empty_postgres():
    migrate.down(PG_DSN, all=True)
    try:
        assert migrate.up(PG_DSN) == ALL_VERSIONS
        assert [s for _, s in migrate.status(PG_DSN)] == ["applied"] * len(ALL_VERSIONS)
        import psycopg

        with psycopg.connect(PG_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' ORDER BY table_name"
                )
                tables = {row[0] for row in cur.fetchall()}
                assert {"users", "collections", "documents", "pages", "blocks"} <= tables
                # constraint enforcement: bad document status rejected
                cur.execute(
                    "INSERT INTO users (email, password_hash) VALUES ('a@b.c', 'x') RETURNING id"
                )
                user_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO collections (user_id, name) VALUES (%s, 'c1') RETURNING id",
                    (user_id,),
                )
                collection_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO documents (collection_id, filename, sha256) VALUES (%s, 'f.pdf', %s)",
                    (collection_id, "ab" * 32),
                )
                conn.commit()
                with pytest.raises(Exception):
                    conn.execute(
                        "INSERT INTO documents (collection_id, filename, sha256, status) "
                        "VALUES (%s, 'g.pdf', %s, 'bogus')",
                        (collection_id, "cd" * 32),
                    )
                conn.rollback()
                # duplicate sha256 in same collection rejected (idempotent upload)
                with pytest.raises(Exception):
                    conn.execute(
                        "INSERT INTO documents (collection_id, filename, sha256) VALUES (%s, 'f2.pdf', %s)",
                        (collection_id, "ab" * 32),
                    )
                conn.rollback()
        assert migrate.down(PG_DSN) == [ALL_VERSIONS[-1]]
        assert [s for _, s in migrate.status(PG_DSN)] == ["applied"] * (len(ALL_VERSIONS) - 1) + ["pending"]
        assert migrate.up(PG_DSN) == [ALL_VERSIONS[-1]]  # rollback recovery: re-apply works
    finally:
        migrate.down(PG_DSN, all=True)

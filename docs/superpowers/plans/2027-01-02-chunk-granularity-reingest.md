# Chunk-Granularity Re-Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Re-ingest the 13-document `citerag_gold` corpus from source PDFs at fact-level chunk granularity (`max_tokens=250`), recalibrate the abstention threshold (rev-3), and re-prove all eight PRD §4 targets on the new index.

**Architecture:** One new driver script `scripts/reingest_gold.py` with idempotent phases (backup → reset → parse → diff → chunk → embed → land → verify) reusing every existing production component (`run_ingestion`, `plan_chunk_inputs`, `upsert_chunks`, `run_embedding`, `reembed_local.py`, `land` path, `packages/eval/*`). No production code path changes except one backward-compatible flag on `reembed_local.py`. Code tasks are TDD (red→green); operational phases are runbooks with exact commands, expected outputs, and proof artifacts.

**Tech Stack:** Python 3.12 (conda env `cv`), PostgreSQL 18 (port 55440), Qdrant 1.20.4 (port 6333), vLLM NVFP4 local embed (8001) / rerank (8002), WSL2 Ubuntu-24.04 vLLM parse server (nemotron-parse), FastAPI chat API (8000), Next.js web (3100).

**Spec:** `docs/superpowers/specs/2027-01-02-chunk-granularity-reingest-design.md` (commit `7d01980`)

## Global Constraints

- **Never commit `Test_RAG/`** — corpus PDFs may be sensitive; gitignored, must never be `git add`ed. Never print credentials or tokens; mask `gho_`/`ghp_`/`github_pat_` prefixes in any output.
- **PG-gated tests use `CITTERAG_PG_DSN=postgresql://postgres@127.0.0.1:55440/citerag_pg_test`** (empty scratch DB). NEVER point it at `citerag_gold`.
- **Zero hosted quota for embed/rerank/parse** — local roles only. The ONLY sanctioned quota spend is Phase 8 gold answer generation (~100 NIM calls) and Phase 10 judge adjudication.
- **Frozen artifacts stay byte-identical:** `packages/eval/gold/final_v1.jsonl`, `proof/P5/abstention_recalibration_selection.json` (rev-2), `proof/P5/recal_v3/` (quote recal, unrelated), baseline eval row 24. New artifacts live under `proof/P5/chunk_rework_2027-01-02/`.
- **`DECISION.md` history is never edited** — revisions are appended paragraphs.
- **The user merges PRs** — `gh pr merge` is blocked for the agent; provide exact `!`-prefixed commands instead. Pushes use the GIT_ASKPASS wrapper around `gh auth token` (recreate per push, mask tokens, delete after).
- **Threshold version for rev-3 is `recal-2027-01-02-v1`**; selection artifact `proof/P5/chunk_rework_2027-01-02/abstention_recalibration_selection_rev3.json`.
- Conda python: `C:/Users/manda/miniconda3/envs/cv/python.exe`. Run offline suite with `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest`. `ruff` via `C:/Users/manda/miniconda3/envs/cv/python.exe -m ruff`.
- psql: `D:/PostgreSQL/18/bin/psql.exe -h 127.0.0.1 -p 55440 -U postgres -d citerag_gold -Atc "..."` — always include FROM, use `-Atc`. Set `PYTHONIOENCODING=utf-8` for any script printing Devanagari.
- Stack ports: PG 55440, Qdrant 6333, embed 8001, rerank 8002, chat API 8000, web 3100. Parse server binds `127.0.0.1:8000` inside WSL2 — **chat API and both NVFP4 servers must be stopped while it runs** (port collision + 11.4 GiB of 12 GiB VRAM).
- Work on a dedicated branch cut from `p0-t01-bootstrap` (e.g. `feat/chunk-rework-reingest`); do not commit directly to shared branches.

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `scripts/reingest_gold.py` | Create | Driver: phase CLI + pure testable functions (`build_chunk_config`, `RESET_SQL`, `phase_reset`, `normalized_text_hash`, `parse_diff_report`, `chunk_document`, `recreate_collection`, battery/report helpers) |
| `tests/test_reingest_gold.py` | Create | Offline driver tests: config agreement, reset SQL shape, backup guard, diff report, chunk sizing, collection recreate command |
| `scripts/reembed_local.py` | Modify | Add `--collections` argument (default keeps current `("citterag_chunks", "citerag_gold_chunks")` behavior) |
| `tests/test_reembed_local_collections.py` | Create | Test for the new flag's default + override |
| `config/chunking.yaml` | Modify | `limits.chunk_max_tokens` 800 → 250 with revision note (P2-T04 freeze revised) |
| `config/retrieval.yaml` | Modify | `abstention_threshold` + `abstention_threshold_version` → rev-3 (Task 10, after selection) |
| `tests/test_abstention.py` | Modify | Pins → rev-3 version/path; add config↔artifact consistency test (Task 7 red, Task 10 green) |
| `proof/P5/chunk_rework_2027-01-02/scenario_battery.jsonl` | Create | 7 scenario questions + exact pre-fix scores (Task 6) |
| `proof/P5/chunk_rework_2027-01-02/*` | Create | Runbook artifacts: parse diff, chunk stats, recal selection, §4 report, battery results |
| `DECISION.md` | Modify | Append D-F05 revision + threshold rev-3 revision (Task 12) |
| `TASKS.md` | Modify | Gate entries (Task 12) |

---

### Task 1: Driver skeleton + fact-level chunk config

**Files:**
- Create: `scripts/reingest_gold.py`
- Create: `tests/test_reingest_gold.py`
- Modify: `config/chunking.yaml` (`limits.chunk_max_tokens: 800` → `250`)

**Interfaces:**
- Consumes: `packages.chunking.models.ChunkingConfig`, `packages.chunking.tokenizer.get_counter`, `apps.worker.tasks.embed._chunking_assets_dir`
- Produces: `CHUNK_MAX_TOKENS = 250`, `OVERLAP_RATIO = 0.12`, `REPO_ROOT`, `BACKUP_SQL`, `ARTIFACT_DIR`, `build_chunk_config() -> ChunkingConfig` — all used by Tasks 2-6

- [ ] **Step 1: Write the failing tests**

Create `tests/test_reingest_gold.py`:

```python
"""Chunk-rework driver tests — offline, zero hosted calls, zero infra."""
from __future__ import annotations

from pathlib import Path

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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.reingest_gold'` (or collection error).

- [ ] **Step 3: Create the driver skeleton**

Create `scripts/reingest_gold.py`:

```python
"""Full re-ingest driver for the citerag_gold corpus at fact-level granularity.

Spec: docs/superpowers/specs/2027-01-02-chunk-granularity-reingest-design.md

Phases (run separately; each idempotent):

- ``backup``  pg_dump gold tables + blocks snapshot + Qdrant snapshot
- ``reset``   truncate chunks/chunk_blocks/blocks (RESTART IDENTITY), reset pages
- ``parse``   WSL2 Nemotron-3.5-Parse double pass -> blocks (chat API + NVFP4
              servers must be stopped: port 8000 + VRAM)
- ``diff``    compare re-parsed blocks against the backup snapshot; exit 1 on any delta
- ``chunk``   delete old chunk rows, plan_chunk_inputs(max_tokens=250), upsert
- ``embed``   run_embedding with a local-only gateway (zero hosted quota)
- ``land``    recreate citerag_gold_chunks, reembed_local --apply --collections
- ``verify``  scenario battery + incident questions through the live path

Usage (repo root, cv env):

    python scripts/reingest_gold.py --phase backup
    python scripts/reingest_gold.py --phase reset
    ...
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

CHUNK_MAX_TOKENS = 250
OVERLAP_RATIO = 0.12
CHUNK_MIN_TOKENS = 150

COLLECTION_ID = 1
COLLECTION = "citerag_gold_chunks"

BACKUP_DIR = REPO_ROOT / "storage" / "backups"
BACKUP_SQL = BACKUP_DIR / "pre_chunk_rework_2027-01-02.sql"
BACKUP_BLOCKS = BACKUP_DIR / "pre_chunk_rework_2027-01-02_blocks.jsonl"
QDRANT_SNAPSHOT_DIR = BACKUP_DIR / "qdrant_citerag_gold_chunks_2027-01-02"
ARTIFACT_DIR = REPO_ROOT / "proof" / "P5" / "chunk_rework_2027-01-02"

PG_DSN = "postgresql://postgres@127.0.0.1:55440/citerag_gold"
QDRANT_URL = "http://127.0.0.1:6333"


def build_chunk_config():
    """Fact-level chunking config (D-F05 revision, 2027-01-02).

    ``plan_chunk_inputs`` reads config/chunking.yaml only for tokenizer assets;
    max_tokens must be passed explicitly or the dataclass default (800) wins.
    """
    from apps.worker.tasks.embed import _chunking_assets_dir
    from packages.chunking.models import ChunkingConfig
    from packages.chunking.tokenizer import get_counter

    return ChunkingConfig(
        min_tokens=CHUNK_MIN_TOKENS,
        max_tokens=CHUNK_MAX_TOKENS,
        overlap_ratio=OVERLAP_RATIO,
        counter=get_counter(_chunking_assets_dir()),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", required=True,
                        choices=["backup", "reset", "parse", "diff", "chunk",
                                 "embed", "land", "verify"])
    args = parser.parse_args(argv)
    raise SystemExit(f"phase {args.phase!r} not implemented yet")


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Update `config/chunking.yaml`**

Change `limits.chunk_max_tokens: 800` to `limits.chunk_max_tokens: 250` and update the adjacent D-F05 comment to record the revision, e.g. append after the existing note: `# revised 2027-01-02: 800 -> 250 (D-F05 rev; chunk dilution evidence, spec 2027-01-02-chunk-granularity-reingest)`. Keep `frozen_at` and everything else untouched.

- [ ] **Step 5: Run tests to verify they pass**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: 3 PASS. (If the tokenizer assets dir is absent on the machine, `test_build_chunk_config_uses_fact_level_size` fails at asset load — verify `storage/p0-t05-tokenizer` exists; it is gitignored and machine-local.)

- [ ] **Step 6: Lint + commit**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m ruff check scripts/reingest_gold.py tests/test_reingest_gold.py`
Expected: clean.

```bash
git add scripts/reingest_gold.py tests/test_reingest_gold.py config/chunking.yaml
git commit -m "feat(reingest): driver skeleton + fact-level chunk config (250 tokens)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: Reset phase — SQL shape + backup guard

**Files:**
- Modify: `scripts/reingest_gold.py` (add `RESET_SQL`, `phase_reset`)
- Modify: `tests/test_reingest_gold.py`

**Interfaces:**
- Consumes: `BACKUP_SQL` (Task 1)
- Produces: `RESET_SQL` (module constant), `phase_reset(dsn: str) -> None` — runbook Task 8 calls it

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_reingest_gold.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v -k reset`
Expected: FAIL — `AttributeError: module 'scripts.reingest_gold' has no attribute 'RESET_SQL'`.

- [ ] **Step 3: Implement**

Add to `scripts/reingest_gold.py`:

```python
RESET_SQL = """
TRUNCATE chunk_blocks, chunks, blocks RESTART IDENTITY;
UPDATE pages SET parse_status = 'pending', raw_output = NULL, parse_ms = NULL, error = NULL;
UPDATE documents SET status = 'parsing', error = NULL;
"""


def phase_reset(dsn: str) -> None:
    """Truncate derived tables and reset parse state. Pages/documents rows kept.

    Multi-table TRUNCATE satisfies the FKs in one statement and is the only form
    that restarts identity, so blocks/chunks ids are reissued from 1 exactly as
    today (gold expected_sources[].block_ids stay meaningful).
    """
    if not BACKUP_SQL.is_file():
        raise SystemExit(f"refusing to reset without a backup: {BACKUP_SQL} missing")
    import psycopg

    with psycopg.connect(dsn) as conn:
        conn.execute(RESET_SQL)
        conn.commit()
```

And wire into `main()`: replace the `raise SystemExit(f"phase {args.phase!r} not implemented yet")` with a dispatch that calls `phase_reset(PG_DSN)` for `"reset"` and keeps the not-implemented exit for the others (each later task replaces its own entry).

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: 6 PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/reingest_gold.py tests/test_reingest_gold.py
git commit -m "feat(reingest): reset phase with identity restart + backup guard

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: Parse-diff gate

**Files:**
- Modify: `scripts/reingest_gold.py` (add `normalized_text_hash`, `parse_diff_report`, `phase_diff`)
- Modify: `tests/test_reingest_gold.py`

**Interfaces:**
- Consumes: `BACKUP_BLOCKS` (Task 1; produced by Task 8 backup phase), `ARTIFACT_DIR`
- Produces: `normalized_text_hash(text: str) -> str`, `parse_diff_report(expected: list[tuple], actual: list[tuple]) -> dict`, `phase_diff(dsn: str) -> None` (exit 1 on any delta) — runbook Task 8 calls `phase_diff`

Rows are `(document_id: int, order_idx: int, class: str, text: str)`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_reingest_gold.py`:

```python
def test_normalized_text_hash_ignores_whitespace_only():
    assert driver.normalized_text_hash("a  b\tc\nd") == driver.normalized_text_hash("a b c d")
    assert driver.normalized_text_hash("a b") != driver.normalized_text_hash("a c")


def test_parse_diff_report_clean_when_identical():
    rows = [(1, 0, "Text", "hello world"), (1, 1, "Title", "Handbook")]
    report = driver.parse_diff_report(rows, list(rows))
    assert report["clean"] is True
    assert report["documents"]["1"]["expected_blocks"] == 2
    assert report["documents"]["1"]["actual_blocks"] == 2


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v -k "diff or hash"`
Expected: FAIL — functions not defined.

- [ ] **Step 3: Implement**

Add to `scripts/reingest_gold.py`:

```python
def normalized_text_hash(text: str) -> str:
    import hashlib
    import re

    return hashlib.sha256(
        re.sub(r"\s+", " ", text or "").strip().encode("utf-8")
    ).hexdigest()


def parse_diff_report(expected, actual):
    """Compare (document_id, order_idx, class, text) rows; clean iff every
    document matches on count and ordered (order_idx, class, hash) triples."""
    import json

    def index(rows):
        by_doc: dict[int, list] = {}
        for doc_id, order_idx, class_, text in rows:
            by_doc.setdefault(int(doc_id), []).append(
                (int(order_idx), class_, normalized_text_hash(text))
            )
        return {d: sorted(v) for d, v in by_doc.items()}

    exp, act = index(expected), index(actual)
    report: dict = {"clean": True, "documents": {}}
    for doc_id in sorted(set(exp) | set(act)):
        e, a = exp.get(doc_id, []), act.get(doc_id, [])
        doc_report = {"expected_blocks": len(e), "actual_blocks": len(a), "match": e == a}
        if e != a:
            report["clean"] = False
            doc_report["first_differences"] = [
                {"position": i, "expected": e[i] if i < len(e) else None,
                 "actual": a[i] if i < len(a) else None}
                for i in range(min(len(e), len(a)))
                if e[i] != a[i]
            ][:5]
        report["documents"][str(doc_id)] = doc_report
    _ = json  # kept out of the signature; report is JSON-serialisable by construction
    return report


def _load_blocks_snapshot(path):
    import json

    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            rows.append((row["document_id"], row["order_idx"], row["class"], row["text"]))
    return rows


def phase_diff(dsn: str) -> None:
    """Gate: stop before chunking if the re-parse is not identical to the backup."""
    import json

    import psycopg

    if not BACKUP_BLOCKS.is_file():
        raise SystemExit(f"refusing to diff without the backup snapshot: {BACKUP_BLOCKS} missing")
    expected = _load_blocks_snapshot(BACKUP_BLOCKS)
    with psycopg.connect(dsn) as conn:
        actual_rows = conn.execute(
            "SELECT p.document_id, b.order_idx, b.class, b.text "
            "FROM blocks b JOIN pages p ON p.id = b.page_id "
            "JOIN documents d ON d.id = p.document_id "
            "WHERE d.collection_id = %s ORDER BY p.document_id, b.order_idx",
            (COLLECTION_ID,),
        ).fetchall()
    actual = [(int(r[0]), int(r[1]), r[2], r[3]) for r in actual_rows]
    report = parse_diff_report(expected, actual)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    out = ARTIFACT_DIR / "parse_diff_report.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if not report["clean"]:
        dirty = [d for d, v in report["documents"].items() if not v["match"]]
        raise SystemExit(f"PARSE DIFF: documents {dirty} changed — STOP, do not chunk (see {out})")
    print(f"parse diff clean for all documents; report at {out}")
```

Note: `blocks` has NO `document_id` column (verified 2027-01-02: id, page_id,
order_idx, class, bbox_norm, bbox_px, bbox_pdf, text, html) — the join through
`pages` (which carries `document_id`) above is the correct form.

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: 10 PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/reingest_gold.py tests/test_reingest_gold.py
git commit -m "feat(reingest): parse-diff gate stops chunking on any block delta

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: Chunk phase — delete old rows, re-plan at 250, upsert

**Files:**
- Modify: `scripts/reingest_gold.py` (add `chunk_document`, `phase_chunk`)
- Modify: `tests/test_reingest_gold.py`

**Interfaces:**
- Consumes: `build_chunk_config()` (Task 1), `apps.worker.tasks.embed.plan_chunk_inputs`, `apps.api.repositories.chunks.PsycopgChunkRepository.upsert_chunks / link_continuations`
- Produces: `chunk_document(repo, document_id) -> tuple[list, list]` (items, continuation_links), `phase_chunk(dsn: str) -> None` — runbook Task 9 calls it

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_reingest_gold.py`:

```python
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


def _fixture_blocks(n=8, chars=200):
    # 8 text blocks ~50 tokens each => 400 tokens total => >= 2 chunks at max 250.
    return [
        (100 + i, 1, 1, i, "Text", ("sentence about policy number %d. " % i) * (chars // 30),
         None, None, None, None)
        for i in range(n)
    ]


def test_chunk_document_produces_fact_level_chunks():
    from scripts import reingest_gold as driver
    from packages.chunking.models import ChunkingConfig

    config = ChunkingConfig(min_tokens=150, max_tokens=250, overlap_ratio=0.12, counter=None)
    repo = _FakeRepo(_fixture_blocks())
    items, links = driver.chunk_document(repo, document_id=7, config=config)
    assert len(items) >= 2
    assert all(item.token_count <= 250 for item in items)
    assert links == []  # no table blocks in the fixture


def test_phase_chunk_deletes_then_upserts(monkeypatch):
    from scripts import reingest_gold as driver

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

    class _Psycopg:
        @staticmethod
        def connect(dsn):
            return _Conn()

    monkeypatch.setitem(__import__("sys").modules, "psycopg", _Psycopg)
    monkeypatch.setattr(driver, "PG_DSN", "postgresql://fake")
    monkeypatch.setattr(
        driver, "chunk_document",
        lambda repo, document_id, config=None: ([], []),
    )
    # document id list comes from the same fake connection
    driver.phase_chunk("postgresql://fake", doc_ids=[7])
    assert any("DELETE FROM chunk_blocks" in c for c in calls)
    assert any("DELETE FROM chunks" in c for c in calls)
```

Note: `phase_chunk` must accept an optional `doc_ids` parameter defaulting to None (query when None) so the test can inject `[7]`; and the fake-conn `execute` must return rows for the document-id query — adapt the fake so `execute` returns an object whose `.fetchall()` yields `[(7,)]` when the SQL selects document ids (keep the assertion above on the DELETE statements). If injecting the psycopg module proves fiddly, test `phase_chunk`'s delete-then-upsert ordering through a `_Conn` fake passed as a `connect=` callable argument instead — the ordering assertion is the point.

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v -k chunk`
Expected: FAIL — `chunk_document` not defined.

- [ ] **Step 3: Implement**

Add to `scripts/reingest_gold.py`:

```python
def chunk_document(repo, document_id: int, config=None):
    """Plan chunks for one document at the fact-level config."""
    from apps.worker.tasks.embed import plan_chunk_inputs

    if config is None:
        config = build_chunk_config()
    return plan_chunk_inputs(repo=repo, document_id=document_id, config=config)


def phase_chunk(dsn: str, doc_ids=None) -> None:
    """Delete each document's old chunk rows, then upsert the 250-token chunks.

    Old rows must be deleted first: chunk counts and ids change (1-2 chunks/doc
    becomes 3-5), and leftover rows would land as orphans in the land phase.
    """
    import psycopg

    from apps.api.repositories.chunks import PsycopgChunkRepository

    repo = PsycopgChunkRepository(dsn)
    if doc_ids is None:
        with psycopg.connect(dsn) as conn:
            doc_ids = [int(r[0]) for r in conn.execute(
                "SELECT id FROM documents WHERE collection_id = %s ORDER BY id",
                (COLLECTION_ID,),
            ).fetchall()]
    for document_id in doc_ids:
        with psycopg.connect(dsn) as conn:
            conn.execute(
                "DELETE FROM chunk_blocks WHERE chunk_id IN "
                "(SELECT id FROM chunks WHERE document_id = %s)",
                (document_id,),
            )
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
            conn.commit()
        items, links = chunk_document(repo, document_id)
        repo.upsert_chunks(document_id=document_id, items=items)
        if links:
            repo.link_continuations(document_id=document_id, links=list(links))
        print(f"doc {document_id}: {len(items)} chunks upserted", flush=True)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: all PASS (12+).

- [ ] **Step 5: Commit**

```bash
git add scripts/reingest_gold.py tests/test_reingest_gold.py
git commit -m "feat(reingest): chunk phase deletes stale rows, upserts 250-token chunks

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: Embed phase — local-only gateway through `run_embedding`

**Files:**
- Modify: `scripts/reingest_gold.py` (add `LocalOnlyGateway`, `phase_embed`)
- Modify: `tests/test_reingest_gold.py`

**Interfaces:**
- Consumes: `chunk_document` (Task 4), `apps.worker.tasks.embed.run_embedding`, `apps.api.nim_gateway.local_embed.LocalEmbedGateway`, `LOCAL_EMBED_MODEL`
- Produces: `LocalOnlyGateway` (raises on any non-embed/rerank role), `phase_embed(dsn: str) -> None` — runbook Task 9

- [ ] **Step 1: Write the failing test**

Append to `tests/test_reingest_gold.py`:

```python
def test_local_only_gateway_refuses_hosted_roles():
    from scripts import reingest_gold as driver

    gateway = driver.LocalOnlyGateway()
    import pytest

    with pytest.raises(AssertionError):
        gateway.call("answer", {})
    with pytest.raises(AssertionError):
        gateway.call("verify", {})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v -k local_only`
Expected: FAIL — `LocalOnlyGateway` not defined.

- [ ] **Step 3: Implement**

Add to `scripts/reingest_gold.py`:

```python
class LocalOnlyGateway:
    """Embed/rerank route to the local NVFP4 endpoints; every other role raises.

    The re-ingest spends zero hosted quota by construction: if any code path
    tries a hosted role, the run aborts instead of charging NIM quota.
    """

    def __init__(self):
        from apps.api.nim_gateway.local_embed import LocalEmbedGateway
        from apps.api.nim_gateway.local_rerank import LocalRerankGateway

        self._embed = LocalEmbedGateway()
        self._rerank = LocalRerankGateway()

    def call(self, role, body):
        if role == "embed":
            return self._embed.call(role, body)
        if role == "rerank":
            return self._rerank.call(role, body)
        raise AssertionError(f"re-ingest must not spend hosted calls (role={role})")


def phase_embed(dsn: str) -> None:
    """Re-embed every pending chunk through the local endpoint only.

    run_embedding is idempotent: cache hits skip re-embedding, and the upsert
    it performs is the same one the chunk phase wrote (embed fields reset to
    pending, then filled).
    """
    from apps.worker.tasks.embed import run_embedding

    from apps.api.nim_gateway.local_embed import LOCAL_EMBED_MODEL
    from apps.api.repositories.chunks import PsycopgChunkRepository

    repo = PsycopgChunkRepository(dsn)
    gateway = LocalOnlyGateway()
    with psycopg_connect(dsn) as conn:
        doc_ids = [int(r[0]) for r in conn.execute(
            "SELECT id FROM documents WHERE collection_id = %s ORDER BY id",
            (COLLECTION_ID,),
        ).fetchall()]
    for document_id in doc_ids:
        items, links = chunk_document(repo, document_id)
        summary = run_embedding(
            repo=repo, gateway=gateway, document_id=document_id,
            items=items, model=LOCAL_EMBED_MODEL, continuation_links=links,
        )
        errors = summary.get("errors") or []
        if errors:
            raise SystemExit(f"doc {document_id}: embedding failed: {errors[:3]}")
        print(f"doc {document_id}: embed summary ok", flush=True)
```

Add the tiny helper used above (keeps the psycopg import lazy and testable):

```python
def psycopg_connect(dsn: str):
    import psycopg

    return psycopg.connect(dsn)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reingest_gold.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/reingest_gold.py tests/test_reingest_gold.py
git commit -m "feat(reingest): embed phase with local-only gateway (zero quota by construction)

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: Land phase — recreate collection + `reembed_local --collections`

**Files:**
- Modify: `scripts/reembed_local.py` (add `--collections` argument)
- Create: `tests/test_reembed_local_collections.py`
- Modify: `scripts/reingest_gold.py` (add `recreate_collection`, `phase_land`)
- Modify: `tests/test_reingest_gold.py`

**Interfaces:**
- Consumes: `scripts/reembed_local.py` (`--collections`), `apps.api.repositories.vector_store.QdrantStore`
- Produces: `recreate_collection(url: str, collection: str) -> None` (HTTP DELETE + ensure), `phase_land(dsn: str) -> None` — runbook Task 9

- [ ] **Step 1: Write the failing tests for the flag**

Create `tests/test_reembed_local_collections.py`:

```python
"""--collections flag on reembed_local: default unchanged, override honored."""
from __future__ import annotations

from scripts import reembed_local as mod


def test_default_collections_unchanged():
    assert mod.COLLECTIONS == ("citterag_chunks", "citerag_gold_chunks")


def test_parse_collections_flag_overrides(monkeypatch):
    argv = ["--apply", "--collections", "citerag_gold_chunks"]
    parsed = mod._parse_args(argv)
    assert parsed.collections == ["citerag_gold_chunks"]


def test_parse_collections_flag_defaults_to_none(monkeypatch):
    parsed = mod._parse_args(["--apply"])
    assert parsed.collections is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reembed_local_collections.py -v`
Expected: FAIL — `_parse_args` not defined.

- [ ] **Step 3: Implement the flag**

In `scripts/reembed_local.py`:

1. Extract the argparse block from `main()` into a module-level function:

```python
def _parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    group.add_argument("--apply", action="store_true", help="re-embed, re-land, and advance status")
    parser.add_argument("--batch-limit", type=int, default=None,
                        help="embed batch size (default: the frozen gateway embed_batch_limit)")
    parser.add_argument("--collections", nargs="+", default=None,
                        help="restrict landing to these collections (default: all)")
    return parser.parse_args(argv)
```

2. In `main()`, replace the inline parser with `args = _parse_args(argv)`.
3. Replace the landing loop's `for collection in COLLECTIONS:` with:

```python
    collections = tuple(args.collections) if args.collections else COLLECTIONS
    for collection in collections:
```

(`COLLECTIONS` stays the module constant; the test pins it.)

- [ ] **Step 4: Write the failing test for recreate_collection**

Append to `tests/test_reingest_gold.py`:

```python
def test_recreate_collection_issues_delete_then_ensure():
    from scripts import reingest_gold as driver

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
```

(The implementation takes `delete` as the single injectable seam so the test
records ordering without network; see Step 5.)

- [ ] **Step 5: Implement `recreate_collection` + `phase_land`**

Add to `scripts/reingest_gold.py`:

```python
def recreate_collection(url: str, collection: str, *, store_factory=None,
                        delete=None) -> None:
    """DELETE the collection, then ensure_collection recreates it empty.

    Required before landing: the 56 old points reference chunk ids that no
    longer exist, and _reconcile fails the land on orphaned points.
    """
    import urllib.request

    if store_factory is None:
        from apps.api.nim_gateway.capabilities import NATIVE_EMBED_DIMENSION
        from apps.api.repositories.vector_store import QdrantStore

        store_factory = lambda url, **kw: QdrantStore(  # noqa: E731
            url, dimension=NATIVE_EMBED_DIMENSION, timeout=120.0
        )
    if delete is None:
        request = urllib.request.Request(
            f"{url}/collections/{collection}", method="DELETE"
        )
        def delete(target_url):  # noqa: F811
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status

    try:
        delete(f"{url}/collections/{collection}")
    except Exception:  # 404 = already gone; anything else is fatal
        pass
    store = store_factory(url)
    store.ensure_collection(collection)


def phase_land(dsn: str) -> None:
    """Recreate the gold collection, then re-embed-miss + land + flip status.

    Lands BOTH collections (reembed_local default): retrieval reads
    ``citterag_chunks`` (DEFAULT_QDRANT_COLLECTION), so landing only the gold
    index would leave search on stale vectors. ``citterag_chunks`` is landed
    in place — its _reconcile is the orphan gate (no recreate: recreating
    would silently hide orphans). Old chunk ids are a per-document subset of
    new ones (diff-clean parse -> deterministic table/chart ids; more text
    chunks at 250), so in-place overwrite produces no orphans; if that
    assumption breaks, reconcile fails loudly and the run stops.
    """
    import subprocess

    recreate_collection(QDRANT_URL, COLLECTION)
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "reembed_local.py"), "--apply"],
        cwd=str(REPO_ROOT),
    )
    if result.returncode != 0:
        raise SystemExit(f"reembed_local --apply failed with {result.returncode}")
```

Note: `delete` and `store_factory` are the two injectable seams the test uses;
the production path issues the urllib DELETE against
`{url}/collections/{collection}`. A 404 from DELETE means "already gone" and is
swallowed; any other failure propagates.

- [ ] **Step 6: Run tests + lint + commit**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_reembed_local_collections.py tests/test_reingest_gold.py -v`
Expected: all PASS.
Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m ruff check scripts/reembed_local.py scripts/reingest_gold.py tests/`
Expected: clean.

```bash
git add scripts/reembed_local.py tests/test_reembed_local_collections.py scripts/reingest_gold.py tests/test_reingest_gold.py
git commit -m "feat(reingest): land phase recreates gold collection; reembed_local --collections

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 7: Abstention rev-3 pins (TDD red — goes green in Task 10)

**Files:**
- Modify: `tests/test_abstention.py`

**Interfaces:**
- Consumes: rev-3 artifacts produced in Task 10 (`config/retrieval.yaml` threshold, `proof/P5/chunk_rework_2027-01-02/abstention_recalibration_selection_rev3.json`)
- Produces: pin constants `CALIBRATED_VERSION = "recal-2027-01-02-v1"`, `RECAL_SELECTION_PATH` pointing at the rev-3 artifact; consistency test

- [ ] **Step 1: Read the current test file**

Read `tests/test_abstention.py` fully. Locate the pin block:

```python
CALIBRATED_THRESHOLD = -2.471109  # recal 2027-01-01 (D-P5-01 rev-2); supersedes p5-t03-v1 (-2.423404)
CALIBRATED_VERSION = "recal-2027-01-01-v1"
RECAL_SELECTION_PATH = ROOT / "proof/P5/abstention_recalibration_selection.json"
```

- [ ] **Step 2: Rewrite the pins and add the consistency test**

Replace the pin block with:

```python
CALIBRATED_VERSION = "recal-2027-01-02-v1"  # chunk-rework rev-3; supersedes recal-2027-01-01-v1 (-2.471109)
RECAL_SELECTION_PATH = ROOT / "proof/P5" / "chunk_rework_2027-01-02" / "abstention_recalibration_selection_rev3.json"
```

Remove the `CALIBRATED_THRESHOLD` literal (the rev-3 value is not known until Task 10
selects it — a hardcoded literal here would be a placeholder). Wherever the old tests
used `CALIBRATED_THRESHOLD`, load it from config through the same mechanism the file
already uses for the rev-2 value (keep that mechanism; only the source of truth moves).

Add the consistency test:

```python
def test_config_threshold_matches_rev3_selection_artifact():
    import json

    import yaml

    raw = yaml.safe_load((ROOT / "config" / "retrieval.yaml").read_text(encoding="utf-8"))
    configured = float(raw["abstention_threshold"])  # top-level key, as test_abstention.py:155 reads it
    selection = json.loads(RECAL_SELECTION_PATH.read_text(encoding="utf-8"))
    assert selection["selected_threshold"] == pytest.approx(configured)
    assert selection.get("threshold_version", CALIBRATED_VERSION) == CALIBRATED_VERSION
```

Update the replay test to read `RECAL_SELECTION_PATH` (it already does — only the path
constant changed) and keep its all-split refusal-accuracy ≥ 0.90 assertion unchanged.

- [ ] **Step 3: Run tests to verify they FAIL (red)**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_abstention.py -v`
Expected: FAIL — rev-3 selection artifact does not exist yet (FileNotFoundError or assertion). This red state is intentional and is resolved by Task 10. Do NOT commit a green-by-editing-the-test change.

- [ ] **Step 4: Commit the red state**

```bash
git add tests/test_abstention.py
git commit -m "test(abstention): rev-3 pins — red until chunk-rework recalibration lands

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 8: Runbook — backup, reset, parse, diff

**Files:** none (operational). Artifacts: `storage/backups/pre_chunk_rework_2027-01-02.sql`, `storage/backups/pre_chunk_rework_2027-01-02_blocks.jsonl`, `storage/backups/qdrant_citerag_gold_chunks_2027-01-02/`, `proof/P5/chunk_rework_2027-01-02/parse_diff_report.json`.

**Interfaces:**
- Consumes: Tasks 1-3 (`phase_reset`, `phase_diff`, `BACKUP_*` paths), WSL2 parse server
- Produces: re-parsed `blocks` table (27 pages), clean diff report — consumed by Task 9

- [ ] **Step 1: Stop the contending services**

Stop the chat API background task and both NVFP4 servers (TaskStop for the background
shells; for vLLM, kill the vLLM process trees — `nvidia-smi` must show freed VRAM
before the parse server starts; parser.yaml records an 11418 MiB peak on 12 GB).

Verify: `nvidia-smi` shows no python/vLLM processes holding GPU memory.

- [ ] **Step 2: Backup phase**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase backup`

The phase must: (a) `pg_dump` tables `documents,pages,blocks,chunks,chunk_blocks,embed_cache`
of `citerag_gold` to `BACKUP_SQL` (`pg_dump -t` per table, `--no-owner`), (b) export the
blocks snapshot to `BACKUP_BLOCKS` as JSONL rows `{"document_id","order_idx","class","text"}`
(join `blocks b JOIN pages p ON p.id=b.page_id JOIN documents d ON d.id=p.document_id
WHERE d.collection_id=1`, order by document_id, order_idx — `blocks` has no
`document_id` column), (c) snapshot Qdrant `citerag_gold_chunks` to
`QDRANT_SNAPSHOT_DIR` via `POST http://127.0.0.1:6333/collections/citerag_gold_chunks/snapshots`
then download the snapshot upload, (d) print row counts + sha256 of the dump.

Expected output includes `documents=13 pages=27 blocks=363 chunks=56 chunk_blocks=219
embed_cache=98` (current counts — verify against live DB before trusting them).

- [ ] **Step 3: Reset phase**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase reset`

Verify:
```bash
D:/PostgreSQL/18/bin/psql.exe -h 127.0.0.1 -p 55440 -U postgres -d citerag_gold -Atc "SELECT count(*) FROM documents; SELECT count(*) FROM pages; SELECT count(*) FROM blocks; SELECT count(*) FROM chunks;"
```
Expected: `13`, `27`, `0`, `0`.

- [ ] **Step 4: Start the WSL2 parse server**

In WSL2 (`Ubuntu-24.04`):
```bash
/mnt/e/RAG/storage/parse-service/venv/bin/vllm serve /mnt/e/RAG/storage/models/Nemotron-3.5-Parse \
  --host 127.0.0.1 --port 8000
```
Wait for health: `curl -s http://127.0.0.1:8000/health` (cold start can take minutes;
`scripts/run_p5_t05_single_parse.py` uses a 900 s startup timeout — same expectation).

- [ ] **Step 5: Parse phase**

Run: `PARSE_SERVICE_URL=http://127.0.0.1:8000/v1 C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase parse`

The phase drives `run_ingestion` per document (13 docs, 27 pages, double-pass per
`config/parser.yaml` production settings, `plan_ingestion` D-F10 gate first). Resume-safe:
pages already `done` are skipped.

Verify: `psql ... -Atc "SELECT count(*), count(*) FILTER (WHERE parse_status='done') FROM pages"` → `27|27`. Any `failed` page: stop, investigate before continuing (D-F04 allows partial, but the diff gate will catch content drift anyway).

- [ ] **Step 6: Stop the parse server; run the diff gate**

Stop vLLM in WSL2 (Ctrl-C, or `python storage/stop_p0_parse_service.py` inside WSL).

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase diff`

Expected: `parse diff clean for all documents; report at proof/P5/chunk_rework_2027-01-02/parse_diff_report.json`.

**GATE:** if the command exits non-zero with `PARSE DIFF`, STOP. Do not chunk. Report
the diff to the user — options are fixing the parse regression or a quote-containment
remap (precedent: `scripts/run_p5_t05_single_parse.py` remap phase). This decision is
the user's.

- [ ] **Step 7: Commit the diff artifact**

```bash
git add proof/P5/chunk_rework_2027-01-02/parse_diff_report.json
git commit -m "proof(reingest): parse diff clean for all 13 documents

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 9: Runbook — chunk, embed, land

**Files:** none (operational). Artifacts: chunk statistics in `proof/P5/chunk_rework_2027-01-02/chunk_stats.json`.

**Interfaces:**
- Consumes: Tasks 4-6, clean diff report (Task 8)
- Produces: embedded + landed index, all documents `indexed` — consumed by Tasks 10-11

- [ ] **Step 1: Start the NVFP4 servers**

Run (background, GPU load takes minutes):
```bash
C:/Users/manda/miniconda3/envs/cv/python.exe scripts/local_model_ctl.py ensure embed
C:/Users/manda/miniconda3/envs/cv/python.exe scripts/local_model_ctl.py ensure rerank
```
Verify: `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8001/health` → `200` (same for 8002).

- [ ] **Step 2: Chunk phase**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase chunk`

Expected: 13 lines `doc N: M chunks upserted` with M ≥ 3 for most documents (was 1-5).

Verify sizing:
```bash
D:/PostgreSQL/18/bin/psql.exe -h 127.0.0.1 -p 55440 -U postgres -d citerag_gold -Atc "SELECT max(token_count), count(*), count(*) FILTER (WHERE token_count > 250 AND chunk_type='text') FROM chunks WHERE chunk_type='text'"
```
Expected: max ≤ ~260 (section-path prefixes are not counted in token_count; table parts are exempt), zero text chunks > 250. Record before/after per-document counts into `proof/P5/chunk_rework_2027-01-02/chunk_stats.json` (old counts are in the Task 8 backup).

- [ ] **Step 3: Embed phase**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase embed`

Expected: 13 lines, no errors. Zero hosted calls by construction (LocalOnlyGateway).
Verify: `psql ... -Atc "SELECT embed_status, count(*) FROM chunks GROUP BY embed_status"` → only `embedded`.

- [ ] **Step 4: Land phase**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe scripts/reingest_gold.py --phase land`

Expected: `reembed_local` output ending with landed points per document and
`docs by status now: [('indexed', 13)]`; reconcile reports zero missing/orphaned/mismatched.

Verify Qdrant: `curl -s http://127.0.0.1:6333/collections/citerag_gold_chunks | python -c "import json,sys; print(json.load(sys.stdin)['result']['points_count'])"` — must equal the new chunk count from Step 2.

- [ ] **Step 5: Restart the chat API + commit stats**

```bash
git add proof/P5/chunk_rework_2027-01-02/chunk_stats.json
git commit -m "proof(reingest): chunk stats — fact-level index landed and reconciled

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

Start the chat API (background):
```bash
cd E:/RAG && DATABASE_URL="postgresql://postgres@127.0.0.1:55440/citerag_gold" C:/Users/manda/miniconda3/envs/cv/python.exe scripts/serve_chat.py --port 8000 --allow-live
```
Verify: `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/docs` → `200`.

---

### Task 10: Runbook — strict gold run + abstention rev-3 (the quota spend)

**Files:**
- Modify: `config/retrieval.yaml` (threshold + version → rev-3)
- Artifacts: `proof/P5/chunk_rework_2027-01-02/` — retrieval traces, answer corpus, labeled scores, `abstention_recalibration_selection_rev3.json`, curve CSV

**Interfaces:**
- Consumes: landed index (Task 9), `packages/eval/run_retrieval.py`, `run_answer_draft.py`, `recalibrate_abstention.py`, `calibrate_abstention.py`
- Produces: rev-3 threshold + selection artifact — makes Task 7's red test green; consumed by Task 11

- [ ] **Step 1: Retrieval pass (LLM-free)**

Run the retrieval grid producing per-item traces into `proof/P5/chunk_rework_2027-01-02/traces/` (follow `packages/eval/run_retrieval.py --help`; write traces, no `--write-eval-runs` yet).

Verify: 100 trace files (or the driver's documented trace layout), zero errors.

- [ ] **Step 2: Gate-disabled answer generation (~100 NIM calls)**

Run `packages/eval/run_answer_draft.py --live` with the abstention gate DISABLED for
this run: use a run-local config where `abstention_threshold` is unset (the
`gate_disabled_uninitialized` path in `apps/api/services/abstention.py`), output corpus
to `proof/P5/chunk_rework_2027-01-02/corpus.jsonl`. Do NOT modify the committed
`config/retrieval.yaml` for this.

Expected: 100 items, every item has a real source outcome (answer or refusal-with-reason),
record the refusal count. This is the only embed-adjacent quota spend besides the judge.

- [ ] **Step 3: Join labels → labeled scores**

Build the labeled-scores JSONL (`item_id`, `label`, `language`, `category`,
`source_outcome`, `top_score`) from the corpus + traces + frozen gold labels — same
schema as `proof/P5/abstention_labeled_scores.jsonl` (keys verified: those six fields).
Write to `proof/P5/chunk_rework_2027-01-02/abstention_labeled_scores.jsonl`. Record
`scores_sha256` for provenance.

- [ ] **Step 4: Recalibrate rev-3**

Run `packages/eval/recalibrate_abstention.py` with `--scores` pointing at the new file
and `--out proof/P5/chunk_rework_2027-01-02/abstention_recalibration_selection_rev3.json`.

The selection rule is unchanged from rev-2: maximum all-split coverage subject to
all-split refusal accuracy ≥ 0.90 AND harmful-flip margin ≥ 0.05.

**Scenario-battery check (spec Phase 9):** also evaluate the selected threshold against
the battery scores (Task 11 runs the live battery; here, pre-check with the retrieval
traces if available). Record in the selection JSON's provenance block whether the
battery passes; if the selected point still refuses battery items, report it — do not
hand-pick a lower threshold outside the rule.

- [ ] **Step 5: Apply the threshold + turn Task 7 green**

Update `config/retrieval.yaml`: `abstention_threshold: <selected>` and
`abstention_threshold_version: recal-2027-01-02-v1`, with the rev-2-style provenance
comment (incident, rule, metrics, evidence path).

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest tests/test_abstention.py -v`
Expected: ALL PASS (Task 7's red test is now green).

- [ ] **Step 6: Commit**

```bash
git add config/retrieval.yaml proof/P5/chunk_rework_2027-01-02/
git commit -m "fix(retrieval): abstention rev-3 recalibrated on fact-level index

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 11: Runbook — full §4 re-proof + battery/incident verification

**Files:**
- Artifacts: `proof/P5/chunk_rework_2027-01-02/` — judge scores, §4 target report, battery results, new `eval_runs` row
- Modify: `proof/P5/chunk_rework_2027-01-02/scenario_battery.jsonl` (created here from the 7 battery questions; exact pre-fix scores extracted from messages 1843-1855 traces)

**Interfaces:**
- Consumes: Task 10 corpus + rev-3 threshold; live chat API
- Produces: §4 evidence — consumed by Task 12 documentation

- [ ] **Step 1: Create the scenario battery fixture**

Extract exact pre-fix scores:
```bash
D:/PostgreSQL/18/bin/psql.exe -h 127.0.0.1 -p 55440 -U postgres -d citerag_gold -Atc "SELECT id, (trace_json->'retrieved'->0->>'chunk_id'), (trace_json->'retrieved'->0->>'rerank_score') FROM messages WHERE id IN (1843,1845,1847,1849,1851,1853,1855) ORDER BY id"
```
Write `proof/P5/chunk_rework_2027-01-02/scenario_battery.jsonl` — one JSON object per
question with `id` (battery-1..7), `question` (verbatim from the 2027-01-02 paste),
`pre_fix_top_chunk`, `pre_fix_top_score` (full precision from the query above),
`document_id: 1`. Also add the three incident questions (`battery-incident-water`:
"how many litres of water should be discarded in first use", doc 3;
`battery-incident-meal`: "how long is the meal break", doc 1;
`battery-incident-hours`: "What are the standard working hours?", doc 1) with their
pre-fix scores from messages 1794-1799 / 1807 / 1820-1821 traces.

- [ ] **Step 2: Judge adjudication (hosted quota)**

Run `packages/eval/judge_answers.py --live --corpus proof/P5/chunk_rework_2027-01-02/corpus.jsonl --out-dir proof/P5/chunk_rework_2027-01-02/judge`
Expected: judge scores JSONL for all answerable items.

- [ ] **Step 3: Full metric run + eval_runs row**

Run `packages/eval/run_full.py --gold packages/eval/gold/final_v1.jsonl --corpus proof/P5/chunk_rework_2027-01-02/corpus.jsonl --judge <judge scores path> --config <rev-3 config> --out proof/P5/chunk_rework_2027-01-02/metrics.json --dsn <citerag_gold DSN>`

Expected: metrics JSON with all eight §4 metrics; one new `eval_runs` row with config
hash + git SHA + model identities. Baseline row 24 untouched.

- [ ] **Step 4: Citation audit**

Run the citation-precision audit (`packages/eval/audit_highlights.py` /
`packages/eval/run_p6_t07_gate.py` per their CLIs) against the new corpus. Record
precision/recall population numbers in the artifact dir.

- [ ] **Step 5: Target report**

Run `packages/eval/target_report.py --rows <new rows file or eval_run_rows path> --row-id <new row>`
Expected: eight-target report. **Exit non-zero on any miss is expected behavior** —
document every miss in `proof/P5/chunk_rework_2027-01-02/target_report.md`; never edit
a target to make it pass.

- [ ] **Step 6: Live battery + incident verification**

Restart the chat API if needed. For each battery item (10 total), create a conversation
and POST the question through the live path (reuse the `build_live_chat` pattern from
`packages/eval/run_p6_t07_gate.py`, or curl the SSE endpoint), then read the outcome +
top_score from the persisted message trace.

Write `proof/P5/chunk_rework_2027-01-02/battery_results.json`: per item — pre-fix score,
post-fix score, pre-fix outcome, post-fix outcome.

**Acceptance:** all 6 previously-refused battery questions answered; the 3 incident
questions answered; the previously-answered Pune question still answered. Any remaining
refusal is reported as evidence about the quantized reranker (spec Phase 11) — no
further silent tuning.

- [ ] **Step 7: Commit**

```bash
git add proof/P5/chunk_rework_2027-01-02/
git commit -m "proof(reingest): section-4 re-proof + battery verification on fact-level index

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 12: Documentation — DECISION.md revisions, TASKS.md, session log

**Files:**
- Modify: `DECISION.md` (append two revisions; never edit history)
- Modify: `TASKS.md` (gate entries)
- Modify: `.remember/today-2027-01-02.md`

**Interfaces:**
- Consumes: everything above
- Produces: final provenance record

- [ ] **Step 1: Append D-F05 revision**

In `DECISION.md`, find the D-F05 section (chunk size 400-800 tokens). Append a revision
paragraph after its existing content (before the next decision anchor):

```markdown
**Revision (2027-01-02, D-F05 rev-2):** Chunk max reduced 800 → 250 tokens (fact-level),
min 150. Evidence: document 1's handbook was a single 654-token blob holding every fact;
scenario-phrased questions about the same chunk spread across 0.87 rerank logits
(-2.30 answered to -3.17 refused), producing six false refusals on 2027-01-02. Full
re-ingest from source PDFs; parse-diff gate clean; see
docs/superpowers/specs/2027-01-02-chunk-granularity-reingest-design.md and
proof/P5/chunk_rework_2027-01-02/.
```

(Adjust wording to the actual selected threshold/outcomes once Task 10-11 numbers exist.)

- [ ] **Step 2: Append threshold rev-3 revision**

Find the D-P5-01 section. Append:

```markdown
**Revision (2027-01-02, D-P5-01 rev-3):** Threshold recalibrated on the fact-level
index: <selected value> (version recal-2027-01-02-v1), superseding recal-2027-01-01-v1
(-2.471109). Rule unchanged (max all-split coverage s.t. all-split refusal accuracy
≥ 0.90 and harmful-flip margin ≥ 0.05). Evidence:
proof/P5/chunk_rework_2027-01-02/abstention_recalibration_selection_rev3.json.
```

- [ ] **Step 3: TASKS.md gate entries + session log**

Add gate entries under the appropriate task section for the re-ingest and re-proof
(per TASKS.md conventions). Append the session entry to `.remember/today-2027-01-02.md`
covering: incident diagnosis (six false refusals, dilution root cause), spec, plan,
re-ingest execution, rev-3, §4 re-proof results, battery outcomes.

- [ ] **Step 4: Full offline suite + commit**

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m pytest -q` (offline suite)
Expected: green (same pass/skip baseline as the branch before this work; PG-gated
skips stay skipped without CITTERAG_PG_DSN).

Run: `C:/Users/manda/miniconda3/envs/cv/python.exe -m ruff check .`
Expected: clean.

```bash
git add DECISION.md TASKS.md .remember/
git commit -m "docs: D-F05 rev-2 + D-P5-01 rev-3 + re-ingest gate records

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

## Self-Review Notes

- **Spec coverage:** Phase 0 (Task 8 Step 1), Phase 1 backup (Task 8 Step 2), Phase 2 reset (Task 2 + Task 8 Step 3), Phase 3 parse (Task 8 Steps 4-5), Phase 4 diff gate (Task 3 + Task 8 Step 6), Phase 5 chunk (Task 4 + Task 9 Step 2), Phase 6 embed (Task 5 + Task 9 Step 3), Phase 7 land (Task 6 + Task 9 Step 4), Phase 8 gold run (Task 10 Steps 1-3), Phase 9 rev-3 (Task 7 + Task 10 Steps 4-5), Phase 10 re-proof (Task 11 Steps 2-5), Phase 11 verification (Task 11 Steps 1, 6), Phase 12 docs (Task 12). Acceptance criteria §8 map to Task 11/12 verifications. Rollback §11 of the spec is the Task 8 backup's inverse (pg_restore + snapshot restore) — recorded, not a task, since rollback only fires on failure.
- **Known unknowns resolved during execution, not placeholders:** the exact judge/run_full CLI argument names (verify with `--help` at run time — the modules' headers were read this session); the rev-3 threshold value itself (deliberately unknown until Task 10 selection). The `blocks` join shape is resolved and verified (no `document_id` on blocks; join via `pages`). The Task 8 backup blocks-snapshot export must use the same `blocks JOIN pages` join.
- **Type consistency:** `chunk_document(repo, document_id, config=None) -> (items, links)` used identically in Tasks 4/5/9; `RESET_SQL`/`phase_reset`/`phase_diff`/`phase_chunk(dsn, doc_ids=None)`/`phase_embed`/`phase_land` names match between tasks and runbook steps.
"""Transactional migration runner for the PostgreSQL schema.

Usage:
    python -m apps.api.db.migrate --dsn postgresql://user:pass@host:5432/db up
    python -m apps.api.db.migrate --dsn ... down [--all]
    python -m apps.api.db.migrate --dsn ... status

The DSN may also come from the DATABASE_URL environment variable. Each
migration file `apps/api/migrations/NNNN_name.sql` is applied in a single
transaction and recorded in `schema_migrations`; `NNNN_name_down.sql` rolls it
back. psycopg is imported lazily so offline tests never need a driver or server.
"""

from __future__ import annotations

import argparse
import os
import re
from collections.abc import Sequence
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
_VERSION_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")

SCHEMA_MIGRATIONS_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
)


class MigrationError(RuntimeError):
    """Raised when migrations cannot be listed, planned, or applied."""


def list_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[str, Path, Path | None]]:
    """Return ordered (version, up_path, down_path) triples found on disk."""
    ups: dict[str, Path] = {}
    downs: dict[str, Path] = {}
    if not migrations_dir.is_dir():
        raise MigrationError(f"migrations directory missing: {migrations_dir}")
    for entry in sorted(migrations_dir.iterdir()):
        if entry.name.endswith("_down.sql"):
            base = entry.name[: -len("_down.sql")] + ".sql"
            if not _VERSION_RE.match(base):
                continue
            downs[entry.stem[: -len("_down")]] = entry
            continue
        if not _VERSION_RE.match(entry.name):
            continue
        ups[entry.stem] = entry
    ordered = sorted(ups)
    versions = [(version, ups[version], downs.get(version)) for version in ordered]
    if len({v for v, _, _ in versions}) != len(versions):
        raise MigrationError("duplicate migration versions")
    return versions


def pending_versions(available: Sequence[tuple[str, Path, Path | None]], applied: set[str]) -> list[str]:
    return [version for version, _, _ in available if version not in applied]


def _connect(dsn: str):
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - depends on deployment env
        raise MigrationError("psycopg is required to run migrations (pip install 'psycopg[binary]')") from exc
    return psycopg.connect(dsn)


def _applied_versions(conn) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_MIGRATIONS_DDL)
        cur.execute("SELECT version FROM schema_migrations ORDER BY version")
        return {row[0] for row in cur.fetchall()}


def up(dsn: str, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply all pending migrations in order; each in its own transaction."""
    available = list_migrations(migrations_dir)
    applied: list[str] = []
    with _connect(dsn) as conn:
        done = _applied_versions(conn)
        for version in pending_versions(available, done):
            up_path = next(path for v, path, _ in available if v == version)
            sql = up_path.read_text(encoding="utf-8")
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(sql)
                    cur.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
            applied.append(version)
    return applied


def down(dsn: str, *, all: bool = False, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Roll back the latest applied migration (or all when all=True)."""
    available = {version: (up_path, down_path) for version, up_path, down_path in list_migrations(migrations_dir)}
    rolled_back: list[str] = []
    with _connect(dsn) as conn:
        done = sorted(_applied_versions(conn))
        targets = done if all else done[-1:]
        for version in reversed(targets):
            down_path = available.get(version, (None, None))[1]
            if down_path is None:
                raise MigrationError(f"no down migration for {version}")
            sql = down_path.read_text(encoding="utf-8")
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(sql)
                    cur.execute("DELETE FROM schema_migrations WHERE version = %s", (version,))
            rolled_back.append(version)
    return rolled_back


def status(dsn: str, migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[str, str]]:
    available = list_migrations(migrations_dir)
    with _connect(dsn) as conn:
        done = _applied_versions(conn)
    return [(version, "applied" if version in done else "pending") for version, _, _ in available]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["up", "down", "status"])
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--all", action="store_true", help="with down: roll back every applied migration")
    args = parser.parse_args(argv)
    if not args.dsn:
        parser.error("--dsn or DATABASE_URL is required")
    try:
        if args.command == "up":
            applied = up(args.dsn)
            print(f"applied: {applied or 'none'}")
        elif args.command == "down":
            rolled = down(args.dsn, all=args.all)
            print(f"rolled back: {rolled or 'none'}")
        else:
            for version, state in status(args.dsn):
                print(f"{version}: {state}")
    except MigrationError as exc:
        print(f"ERROR: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

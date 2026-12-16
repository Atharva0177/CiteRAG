# P1-T01 migration proof (empty local PostgreSQL 16.16)

Generated: 2026-12-14T15:23:14Z, git SHA: 33e3d7b7573e511c8df897e4f8cde40f1a3e141a

Server: conda env pgtest postgresql=16, cluster storage/pgdata, port 55432, db citerag_p1_test (throwaway, trust auth).

## Commands and output

```bash
conda run -n pgtest initdb -D storage/pgdata -U postgres --auth=trust
conda run -n pgtest pg_ctl -D storage/pgdata -o '-p 55432' -l storage/pg.log -w start
createdb -h 127.0.0.1 -p 55432 -U postgres citerag_p1_test
DSN=postgresql://postgres@127.0.0.1:55432/citerag_p1_test
conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" status
0001_initial: pending

conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" up
applied: ['0001_initial']

conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" status
0001_initial: applied

conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" down
rolled back: ['0001_initial']

conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" status
0001_initial: pending

conda run -n cv python -m apps.api.db.migrate --dsn "postgresql://postgres@127.0.0.1:55432/citerag_p1_test" up
applied: ['0001_initial']

CITTERAG_PG_DSN=postgresql://postgres@127.0.0.1:55432/citerag_p1_test conda run -n cv python -m pytest tests/test_migrations.py -q
9 passed in 3.26s
```

## Notes
- PG-backed test covers: tables present, bad document status rejected (CHECK), duplicate (collection_id, sha256) rejected, down rolls back, re-up succeeds (rollback recovery).
- Routine suite stays offline: PG test skips unless CITTERAG_PG_DSN is set (conftest blocks sockets; psycopg uses libpq).
- Full offline suite: 268 passed, 1 skipped (PG test skipped without CITTERAG_PG_DSN).
- `scripts/check.py`: Offline checks passed; no hosted model procedure was invoked.

# P1-T03 proof — render pages, persist exact geometry

Date: 2026-12-15. Branch: `p1-t03-render-geometry` (from `p1-t02-upload-privacy`).
Zero hosted calls: all tests run offline with sockets blocked.

## Implementation

- `apps/worker/tasks/render.py` — `render_document` dispatches PDF vs PNG/JPG/JPEG.
  PDF: every page via `apps/parse_service/render.py::render_pdf_page` (PyMuPDF, 150 dpi, RGB).
  Images: normalized to same page model at native resolution (72 dpi, 1 px = 1 pt).
  Renders exceeding 1664 x 2048 downscale via `fit_dimensions` (aspect preserved, floor, LANCZOS);
  A4/Letter portrait at 150 dpi fit without downscale. Artifacts written to
  `storage/renders/<document_id>/page_NNNN.png`; `RenderError` always names document + page.
- `persist_pages` inserts one `pages` row per record (`parse_status='queued'`,
  `render_dpi`, `render_w`, `render_h`, `scale_to_pdf`, `artifact_path`).
- Migration `0002_pages_artifact_path.sql` (+ down): `ALTER TABLE pages ADD COLUMN artifact_path TEXT`
  (additive; models.py REQUIRED_COLUMNS + Page updated; migration tests aggregate all up files).
- `apps/api/db/repository.py`: `add_page` added to protocol + `PsycopgRepository`.
- `build_render_metadata` gained optional `dpi` param (default 150, P0-T03 behavior unchanged).

## Test evidence — `tests/test_render.py` (13 tests)

Portrait A4 @150 dpi: no downscale, ~1240x1754, RGB, `scale_to_pdf = pdf_px ratio`;
Letter landscape fits; large-format 2000x3000 pt (~4167x6250 px) downscales to bound
(1365x2048, aspect within 1%); rotated Letter landscape matches swapped rect, no downscale;
rotated A4 (1754 wide > 1664) downscales correctly; empty + scanned (image-only) pages render RGB;
3-page doc -> page_no 1..3 + distinct artifacts; PNG/JPG native 72 dpi scale 1.0;
oversized PNG 3000x4000 downscales to bound; persist via fake repo stores all geometry fields;
corrupt PDF / bad page / unsupported ext raise `RenderError` naming page/document.

```
$ conda run -n cv python -m pytest tests/test_render.py tests/test_migrations.py -q
20 passed, 1 skipped in 1.39s

$ CITTERAG_PG_DSN=postgresql://postgres@127.0.0.1:55432/citerag_p1_test conda run -n cv python -m pytest tests/ -q
298 passed, 1 warning in 36.67s

$ conda run -n cv python -m pytest tests/ -q
297 passed, 1 skipped, 1 warning in 31.96s

$ conda run -n cv python scripts/check.py
Offline checks passed; no hosted model procedure was invoked.
```

## PG proof (local PG 16.16, port 55432, db citerag_p1_test)

```
applied: ['0001_initial', '0002_pages_artifact_path']
status: ['applied', 'applied']
page row: (1, 'page_0001.png')          # artifact_path persisted
rolled back: ['0002_pages_artifact_path']  # column gone after down (verified via information_schema)
re-up: ['0002_pages_artifact_path']
PG PROOF OK
```

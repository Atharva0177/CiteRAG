# P1-T04 proof — exact parse contract, lossless raw, dual-coordinate blocks

Date: 2026-12-15. Branch: `p1-t04-parse-postprocess` (from `p1-t03-render-geometry`).
Zero hosted calls / zero live parser: worker takes an injected parser; pytest
uses a fake returning a recorded document.

## Implementation

- `apps/parse_service/postprocess.py` — pure coordinate math: `pixels_to_pdf` /
  `pdf_to_pixels` (bbox_pdf = bbox_px * scale_to_pdf, scale = (72/dpi)/downscale),
  `clip_bbox` (page boundaries, degenerate raises), `normalize_bbox`,
  `block_to_row`/`blocks_to_rows` (class, bbox_norm, bbox_px, bbox_pdf, text, html, order),
  `raw_stages_payload` (lossless JSON of raw stages, control tokens verbatim).
- `apps/worker/tasks/parse.py` — `parse_page(repo, page_id, image_path, parser)`:
  verifies artifact size == persisted geometry, `parser.parse_double`,
  `validate_document`, persists raw stages in `pages.raw_output`, sets
  `parse_status`/`parse_ms`, inserts block rows. Failures mark page `failed` and
  name it (`ParseError: page N: ...`). Retries are P1-T05 scope.
- `apps/api/db/repository.py` — `get_page`, `set_page_parse_result`, `add_block`
  (jsonb casts) in protocol + `PsycopgRepository`.
- Contract constants asserted in tests: prompt
  `</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>`,
  sampling `{max_tokens: 8744, temperature: 0, top_k: 1, repetition_penalty: 1.1}`.

## Test evidence

`tests/test_bbox.py` (9 tests, hand-calculated): 150 dpi scale 0.48
([100,200,300,400]px -> [48,96,144,192]pt); downscaled 2000x3000pt page
(scale 2000/1365, 3000/2048) full-page box -> [0,0,2000,3000]pt; px->pdf->px
round trip; non-positive scale rejected; clipping to page; degenerate boxes
raise; normalization; block row both coordinate forms; ordering.

`tests/test_parse_postprocess.py` (8 tests): raw stage persisted byte-identical
(control tokens `<x_100>`, `</s><s><predict_bbox>` intact); block rows with
bbox_pdf = px*0.48 hand-calc match; size mismatch / parser error / truncated
(finish_reason=length) all mark page failed with `ParseError` naming page;
unknown page; deterministic raw payload; contract constants.

```
$ conda run -n cv python -m pytest tests/test_bbox.py tests/test_parse_postprocess.py -q
17 passed in 0.41s

$ conda run -n cv python -m pytest tests/ -q
314 passed, 1 skipped, 1 warning in 37.94s

$ CITTERAG_PG_DSN=postgresql://postgres@127.0.0.1:55432/citerag_p1_test conda run -n cv python -m pytest tests/ -q
315 passed, 1 warning in 41.53s

$ conda run -n cv python scripts/check.py
Offline checks passed; no hosted model procedure was invoked.
```

## PG proof (local PG 16.16, port 55432, db citerag_p1_test)

```
applied: ['0001_initial', '0002_pages_artifact_path']
page: 1 page_0001.png 0.48
block: 1 Text [48.0, 96.0, 144.0, 192.0]
page after: done 123 {"fullpage": {"raw_out": "<x_1>"}}
bad status rejected: CheckViolation
PG PROOF OK
```

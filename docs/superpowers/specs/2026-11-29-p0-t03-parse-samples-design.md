# P0-T03 parser sample proof design

**Date:** 2026-11-29
**Task:** P0-T03 — Run local parser on three representative pages
**Requirements:** PRD §§6, 7.1 FR-ING-2–4, 14 P0, 16 risk 4; D-F01, D-F04, D-P0-01

## Purpose and boundaries

Prove that the existing pinned WSL2/vLLM parser handles digital, scanned-like, and table-heavy sample pages through rendering, exact-contract inference, postprocessing, coordinate derivation, and overlay generation. Produce inspectable proof for D-P0-01; P0-T08 still owns the gate decision.

This task does not add an ingestion queue, page retry/resume behavior, a second HTTP API, production concurrency selection, hosted calls, or P0-T04 work. PRD.md and DECISION.md remain unchanged. Commit and push require separate user authorization.

## Architecture

### `apps/parse_service/server.py`

Build and exec the existing pinned `vllm serve` argument vector. Validate that the host is loopback and required venv/model paths exist. `start.sh` keeps its current environment, model-revision, and offline-mode preflight, then delegates `serve` to this module. The serving model, BF16 dtype, single-GPU limits, four-sequence bound, memory utilization, chat template, and P0-T02 attention configuration remain unchanged.

### `apps/parse_service/client.py`

Own the explicit live-sample CLI and parser result assembly. Reuse `validate_loopback_url` from `smoke_gpu.py`. Lazily import the installed pinned `nemotron_parse.inference.DocumentParser` and `GenerationSettings` only in the live path.

Set both full-page and crop generation explicitly:

- prompt `</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>`;
- `max_tokens=8744`;
- temperature 0;
- top-k 1;
- repetition penalty 1.1;
- `skip_special_tokens=false`.

Call `parse_double` serially for each fixture. Start with `merge_policy="alternatives"`, as double-pass is baseline and guarded merge has a specific duplicate-table trigger. Preserve full-page and crop raw output, usage, and finish reasons from `stages`. The official parser calls `postprocess_document` with the actual image size; retain its markdown, warnings, blocks, stage data, and inference metadata rather than reimplementing crop selection or merging.

Record crop/region/request counts and overlapping same-class Table/Chart hypotheses. Activate `guarded` only if duplicate-table evidence triggers D-F04. Do not select single-pass during this task.

### `apps/parse_service/render.py`

Render the selected PDF page with PyMuPDF at 150 dpi, RGB, no alpha. Record initial pixel dimensions. If either bound is exceeded, compute one nominal scale `min(1, 1664/initial_width, 2048/initial_height)` and downscale proportionally with Pillow. Never upscale a fitting page.

Use actual raster dimensions for coordinate provenance. Store nominal downscale plus actual X/Y ratios and PDF-point scales. Derive each `bbox_pdf` from `bbox_pixels` using the actual X/Y scales so rounding cannot shift the page-edge mapping. Keep normalized `bbox`, `bbox_pixels`, class, and literal text unchanged.

Draw each predicted pixel box and a class/index label on a copy of the exact parsed RGB image. The overlay has the same dimensions as the parsed image and never mutates coordinate values or source pixels used for inference.

## Fixtures

Commit three deterministic one-page synthetic PDFs under `tests/fixtures/parse/`:

- `digital.pdf`: extractable born-digital prose and heading;
- `scanned.pdf`: image-only PDF created by rasterizing a synthetic source page, with no text layer;
- `table.pdf`: born-digital page containing a populated multi-row/multi-column table.

Include a reproducible generator, README, and manifest containing source facts, expected text/regions, fixture kind, page number, and SHA-256 provenance. The scanned fixture is explicitly scanned-like synthetic evidence, not a claim about real-scanner diversity or broad OCR quality. Generation is a separate maintenance command; tests and live parsing consume committed files without regenerating them.

Pin `PyMuPDF==2.1` in both Conda/bootstrap and WSL parser dependencies. Pin `Pillow==13.0.0` for routine Conda/bootstrap use; retain the official WSL `Pillow==12.2.0`. Do not repin the working GPU stack.

## Data and proof flow

For each sample, serially:

1. Read the committed PDF and manifest entry; verify source SHA-256.
2. Render and hash the exact RGB PNG pixels supplied to the parser.
3. Run double-pass local inference with the fixed contract.
4. Require completed, nonempty, non-truncated full-page and retained crop stages.
5. Add PDF-point coordinates to postprocessed blocks.
6. Write `proof/P0/parse_<kind>.json` and `proof/P0/overlay_<kind>.png` from the same result.
7. Compare raw/postprocessed text and regions against the source page and manifest; record observations in `proof/P0/parse_review.md`.

Each JSON contains sample provenance; render dimensions/scales/hashes; model revision/runtime and exact parse settings; raw full-page and crop stages; markdown/warnings/blocks; double-pass and duplicate/overlap observations; failure details; and explicit Docling fallback status.

When local parsing succeeds, Docling metadata is `activated: false`, `result: not_run`, with reason `local parser succeeded`. Docling is tested only after an actual GPU/OS parser failure under D-F01. A quality concern alone is reported, not silently reclassified as GPU/OS failure.

`parse_review.md` includes exact commands, git SHA, model/runtime identity, source/output hashes, three manual comparisons, double-pass behavior, fallback state, failures, and limitations. It makes no throughput, FA3, production-concurrency, general scan-quality, or D-P0-01-resolution claim.

## Error handling

Transport errors, empty output, truncation, invalid response schema, missing blocks required for a meaningful sample, or proof-write failures leave the sample visibly failed. The CLI returns nonzero if any required sample fails; it never converts a failed sample into an overall success. It continues independent samples where safe so all failures are visible, while GPU work remains serial.

P1 owns per-page retry and resumable document jobs; this P0 smoke does not implement them. Fix client/render defects before rerunning. Activate Docling only for its specified GPU/OS trigger and record the actual result. Do not mark P0-T03 done unless all three required proofs pass or an explicitly authorized requirements-compliant fallback is evidenced.

## Testing and acceptance

Follow RED → GREEN → REFACTOR. Offline tests use doubles/fixtures with sockets blocked and cover:

- launcher command invariants and loopback rejection;
- exact full-page/crop sampling and prompt;
- RGB/150-dpi rendering, no upscaling, bounded downscale, and actual-dimension metadata;
- pixel/PDF-point arithmetic including oversized-page rounding;
- raw control-token and stage preservation;
- postprocessing with actual image size and required block fields;
- overlay dimensions and boxes;
- deterministic names, failure metadata, and nonzero aggregate failure;
- lazy third-party/GPU imports.

Final verification includes Conda `cv` `scripts/check.py`, clean dependency consistency, launcher syntax, WSL `pip check`, artifact/schema/link/hash checks, all three visual comparisons, zero hosted NIM calls, and GPU resource release after shutdown. Update only P0-T03 status/checkboxes after acceptance and proof are complete. Stop after the P0-T03 summary without starting P0-T04, committing, or pushing.

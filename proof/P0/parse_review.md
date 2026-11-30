# P0-T03 local parser sample review

Date: 2026-11-30. Base HEAD recorded by the proof runtime: `74d3b1b4f18d476c9bd6ce620c456592d07ca7ac`. The P0-T03 implementation and these artifacts were uncommitted when the smoke ran.

## Scope and procedure

Three deterministic, non-confidential, one-page fixtures were parsed serially: born-digital text, scanned-like raster-only content, and a table-heavy page. Fixture provenance, expected source text/regions, and source hashes are in `tests/fixtures/parse/manifest.json`. The scanned-like fixture is not evidence of broad real-scanner quality.

The existing local service was started from the repository root:

```bash
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh serve
```

Readiness returned model ID `nemotron-parse` with root `/mnt/e/RAG/storage/models/Nemotron-3.5-Parse`. The documented smoke then ran once against loopback:

```bash
wsl.exe -d Ubuntu-24.04 -- env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 storage/parse-service/venv/bin/python -m apps.parse_service.client --fixtures-dir tests/fixtures/parse --output-dir proof/P0 --base-url http://127.0.0.1:8000/v1
```

Observed process output:

```json
{
  "samples": [
    {"id": "digital", "status": "passed"},
    {"id": "scanned", "status": "passed"},
    {"id": "table", "status": "passed"}
  ],
  "output_dir": "proof/P0",
  "hosted_nim_calls": 0
}
```

The service log contains four HTTP 200 `POST /v1/chat/completions` requests: digital full-page, scanned full-page, table full-page, and one table crop. No hosted NIM credential was used and no hosted NIM call was made.

## Runtime and parse contract

- Model: `nvidia/Nemotron-3.5-Parse`, commit `ea2e1fe486bea3e7d0d505df9bafa4ad562407a0`; served model ID `nemotron-parse`.
- Runtime: WSL2 Linux, Python 3.12.3, `nemotron-parse==3.5.0.post7`, `vllm==0.26.0`, `torch==2.11.0+cu130`, `transformers==5.14.1`, `PyMuPDF==2.1`, and `Pillow==12.2.0`.
- Prompt: `</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>`.
- Full-page and crop sampling: `max_tokens=8744`, temperature 0, top-k 1, repetition penalty 1.1, top-p 1.0, seed 0; `skip_special_tokens=false`.
- Mode: official `DocumentParser.parse_double`, `merge_policy="alternatives"`.
- Every page rendered to RGB at 150 dpi. Initial and actual dimensions were 1275 × 1650, inside the 1664 × 2048 bound, so no downscale occurred. PDF page size was 612 × 792 points; actual scale-to-PDF was `[0.48, 0.48]` on both axes.
- Raw `<x_...>`, `<y_...>`, and `<class_...>` tokens are retained in each full-page and crop stage. All stages finished with `stop`, not length truncation.
- Postprocessing used actual render dimensions. Every final block has class, normalized `bbox`, `bbox_pixels`, text/content, and derived `bbox_pdf`.

## Source, output, and overlay review

| Sample | Requests / crops | Final blocks | Source/output comparison | Overlay comparison |
| --- | --- | --- | --- | --- |
| Digital | 1 / 0 | 1 `Section-header`, 4 `Text` | Markdown contains the exact expected heading and all four born-digital paragraphs. Full-page output used 91 completion tokens. | Red boxes align with the heading and four separate paragraphs; no missing or extra text region was observed. |
| Scanned-like | 1 / 0 | 1 `Section-header`, 3 `Text` | Markdown recovers the exact expected heading and all three paragraphs from a PDF with no extractable text layer. Full-page output used 75 completion tokens. | Red boxes align with the raster heading and three paragraphs; OCR regions match the visible source content. |
| Table-heavy | 2 / 1 | 1 `Section-header`, 1 `Table` | Heading is exact. Postprocessed HTML contains exactly five rows and four columns with every manifest cell value. Full-page/crop outputs used 109/92 completion tokens. | Heading and complete table are enclosed; all five rows and four columns remain visible and aligned. |

The three overlays were reopened during final review. Their small `index:class` labels touch the top-left corners of boxes but do not hide the reviewed text or table structure.

Raw table text is LaTeX `tabular`; postprocessed table content is HTML. The table crop metadata records detector label `table`, score 1.0, crop ID `page__000`, page size `[1275, 1650]`, and crop pixel box `[95, 277, 1177, 845]`.

### Table geometry comparison

The manifest's declared source table box is `[72, 150, 540, 390]` PDF points. The parsed box is `[70.5024, 148.5, 540.2736, 389.8224]`. Signed left/top/right/bottom differences are:

- PDF points: `[-1.4976, -1.5, 0.2736, -0.1776]`.
- Rendered pixels at 150 dpi: `[-3.12, -3.125, 0.57, -0.37]`.

Maximum absolute difference is 1.5 PDF points, or 3.125 rendered pixels. An initial ad hoc validator assertion requiring less than 1 PDF point failed; that threshold was not a PRD acceptance criterion. It was not relabeled as passing. Final independent validation checks exact normalized-to-pixel and pixel-to-PDF coordinate math and reports these source-region differences; the reopened overlay supplies the visual region review. No general geometry-quality threshold is claimed.

## Double-pass and fallback observations

- `alternatives` merge policy was used for all samples.
- Digital and scanned-like pages produced no Table/Chart crop hypotheses.
- Table page produced one Table crop request and one final Table block.
- No same-class Table/Chart overlap hypotheses were recorded. No duplicate-table evidence triggered a switch to `guarded`; single-pass was not selected.
- Docling was not activated for any sample: `activated=false`, `result=not_run`, reason `local parser succeeded`. There was no GPU/OS parser failure requiring D-F01 fallback review.
- No sample error or postprocessing warning was recorded.

## Independent artifact validation

The original WSL proof runtime re-rendered each committed source and validated all six artifacts without starting the service or invoking a model. Checks covered manifest/source identity, SHA-256 values, RGB dimensions, exact parse contract, raw stage completion/control tokens, request/crop counts, required block fields, coordinate math, expected text, exact table cells, overlay format/dimensions/change from source pixels, fallback state, and zero hosted NIM calls.

Results:

```text
digital: blocks=5 requests=1 crops=0 — passed
scanned: blocks=4 requests=1 crops=0 — passed
table: blocks=2 requests=2 crops=1 — passed
All six parser artifacts validated in original WSL proof runtime.
```

Artifact inventory from that validation:

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `proof/P0/parse_digital.json` | 9609 | `904afdab7c84af9f805fb37e20279f8624b7cbce38134ce492ecd8a160d51750` |
| `proof/P0/overlay_digital.png` | 56388 | `733c632806005a3beee88c13cc11046437c140e2526777b8aad2ac0d323e5dd9` |
| `proof/P0/parse_scanned.json` | 8666 | `2e2abdba6cd1173b5e84cbe71998066d7b57028251339f8cca10c69870a90988` |
| `proof/P0/overlay_scanned.png` | 46350 | `0d89c5c2dba29443a2da0dfea0595c12275e11e38437eb07d227ead7993d0678` |
| `proof/P0/parse_table.json` | 10649 | `8451aac394c9b9f4d80fdbca6d6db42a47298ea08a1323d5af9e1e814612f6bf` |
| `proof/P0/overlay_table.png` | 50423 | `68d9f2b13f58ac5ef15c71a6d525f49b0a71d398942e0fce011a15663426e876` |

A separate LaTeX-prefix validator assertion initially failed because of backslash escaping in the inline checker. Direct inspection showed ordinal 92 at the first character and an exact `\begin{tabular}` prefix; the corrected assertion passed. This was a checker defect, not a model-output alteration.

PNG byte hashes must be checked in the original WSL runtime. Conda `cv` uses Pillow 13.0.0 while the proof runtime uses Pillow 12.2.0; their PNG encodings differ, but decoded pixel hashes match. Original WSL PNG and pixel hashes both match the recorded proof values.

## Shutdown and resource release

The validated P0 shutdown helper matched only the pinned local parser API process, sent SIGTERM, and confirmed exit:

```text
Validated parser API PID: 306
Sent SIGTERM to parser API PID 306
Parser API PID 306 exited
Remaining validated parser API processes: 0
```

The service log records `Application shutdown complete.` WSL `nvidia-smi` subsequently reported `0MiB / 12227MiB` and no running processes. Windows reported `NVIDIA GeForce RTX 5070, 0 MiB, 12227 MiB, 0 %`; its compute-app query returned no process rows.

## Offline verification and boundaries

Final routine checks use Conda `cv`, committed fixtures, blocked sockets, and no GPU/model invocation. The completed implementation check run reported:

```text
All checks passed!
60 passed in 4.82s
Offline checks passed; no hosted model procedure was invoked.
```

WSL `pip check` reported `No broken requirements found.` Fixture reproducibility reported `All parse fixtures reproduce byte-for-byte.` WSL `bash -n apps/parse_service/start.sh` and Git whitespace checks passed. Conda's unrelated pre-existing `framequery-api` FastAPI/Uvicorn conflicts were not changed and are not claimed as a clean global Conda `pip check`.

This evidence does not establish throughput, production concurrency, broad real-scanner quality, FA3 execution, or D-P0-01 resolution. The service log shows FlashAttention 2 selected on this Blackwell runtime. P0-T04 was not started.

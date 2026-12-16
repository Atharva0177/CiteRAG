# Local Nemotron Parse service

This directory contains the pinned P0 parser launcher and the explicitly invoked local sample smoke. It is not a production ingestion service. The unauthenticated HTTP server binds to loopback only.

- `start.sh`: creates or validates the separate WSL2 parser environment and model checkout, enables offline mode for serving, and delegates to `server.py`.
- `server.py`: validates local paths and loopback binding, constructs the pinned vLLM command, and replaces the launcher process with vLLM.
- `client.py`: runs the P0-T03 serial double-pass sample procedure through NVIDIA's pinned `DocumentParser` API. Model imports stay lazy so routine tests never load the GPU stack.
- `render.py`: renders PDF pages at 150 dpi to RGB, applies bounded downscaling, preserves actual coordinate scales, and creates overlays.
- `smoke_gpu.py`: contains the separately authorized P0-T02 tensor/model/request smokes and shared exact HTTP payload construction.

## Setup

Prerequisites and the selected runtime are described in the root `README.md`. From the repository root:

```bash
wsl.exe -d Ubuntu-24.04 -u root -- bash -lc 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y python3.12-venv python3.12-dev build-essential'
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh setup
```

Setup downloads the public pinned model and locked Python packages. It does not use hosted NIM credentials. Do not repin Torch, vLLM, or the model to solve an unrelated installation failure.

## Start local service

```bash
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh serve
```

The service uses `http://127.0.0.1:8000/v1`, BF16, one GPU, normal decoding, at most four sequences, and Hub/Transformers offline mode. Stop it with Ctrl+C after the explicit smoke. Keep GPU work serial.

## Explicit P0-T03 sample smoke

Run this local model procedure only as the separately authorized P0-T03 smoke, never from pytest or `scripts/check.py`. Start the service in one terminal, then run this command from the repository root in another:

```bash
wsl.exe -d Ubuntu-24.04 -- env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 storage/parse-service/venv/bin/python -m apps.parse_service.client --fixtures-dir tests/fixtures/parse --output-dir proof/P0 --base-url http://127.0.0.1:8000/v1
```

The command verifies committed fixture hashes, renders each page, runs full-page parsing followed by any Table/Chart crop requests with `merge_policy="alternatives"`, preserves raw stages, postprocesses with actual image dimensions, derives PDF-point boxes, and writes overlays from the same pixels. It processes `digital`, `scanned`, and `table` serially and returns nonzero if any required sample fails.

Successful runs produce:

- `proof/P0/parse_digital.json` and `proof/P0/overlay_digital.png`;
- `proof/P0/parse_scanned.json` and `proof/P0/overlay_scanned.png`;
- `proof/P0/parse_table.json` and `proof/P0/overlay_table.png`.

Manual source/output/overlay comparison is recorded separately in `proof/P0/parse_review.md`. A failed sample remains visibly failed; successful siblings do not hide aggregate failure.

The fixtures are synthetic and non-confidential. This procedure makes zero hosted NIM calls and requires no API key. Docling is not an automatic quality fallback: it requires an actual GPU/OS parser failure and explicit D-F01 handling. Single-pass parsing and production concurrency are outside P0-T03.

## Routine offline checks

```bash
conda run -n cv python scripts/check.py
```

Routine checks use Conda `cv`, committed fixtures, blocked sockets, and no GPU/model invocation. Fixture maintenance and reproducibility commands are documented in `tests/fixtures/parse/README.md`.

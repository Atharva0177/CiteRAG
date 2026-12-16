# P0-T02 clean verification artifacts — 2026-11-27

This directory remediates two evidence gaps in the original [`gpu_smoke.log`](../gpu_smoke.log): missing raw host/Conda inventory and interleaved restart/readiness records. It preserves the original log as historical evidence; P0-T02 closure relies on the intact artifacts below, not transcript-recovered fields.

## Artifact map

| File | Contents |
| --- | --- |
| [`inventory.log`](inventory.log) | Read-only Windows, WSL, GPU, resource, and existing Conda `cv` inventory. Every external command has its exact command line, output, and exit code. |
| [`run1_service.log`](run1_service.log) | First isolated vLLM service lifecycle: launcher command, startup, engine/API PIDs, attention backend, HTTP requests, and service exit code. |
| [`run1_probe.log`](run1_probe.log) | First readiness response, ready-state `nvidia-smi`, inference command, validated SIGTERM, post-shutdown `nvidia-smi`, final memory query, and all exit codes. |
| [`run1_response.json`](run1_response.json) | Complete first HTTP response body, stored separately from service and probe output. |
| [`run1_result.json`](run1_result.json) | First cycle timestamps, durations, response metadata, raw-output hash, exit-code summary, final memory, and status. |
| [`run2_service.log`](run2_service.log) | Second isolated vLLM service lifecycle after the first clean shutdown. |
| [`run2_probe.log`](run2_probe.log) | Second isolated readiness, inference, validated shutdown, and GPU-memory evidence. |
| [`run2_response.json`](run2_response.json) | Complete second HTTP response body, stored separately from service and probe output. |
| [`run2_result.json`](run2_result.json) | Second cycle timestamps, durations, response metadata, raw-output hash, exit-code summary, final memory, and status. |
| [`capture_inventory.py`](capture_inventory.py) | Byte-for-byte copy of the executed inventory helper. |
| [`run_verification_cycle.py`](run_verification_cycle.py) | Byte-for-byte copy of the executed cycle orchestrator, showing separate output streams and result capture. |
| [`stop_service.py`](stop_service.py) | Byte-for-byte copy of the executed shutdown validator. It validates the exact parser API command before SIGTERM and verifies process/GPU cleanup. |

The executed helpers originally lived under ignored `storage/`; audit copies are preserved here. They wrote service output, probe output, and response bodies to separate files. No concurrent writer shared a response or readiness file. Each probe log records the exact `$ ...` command and `[..._exit_code=N]` result. The inventory's descriptive `<local inventory helper>` label is resolved to its actual invocation at the end of [`inventory.log`](inventory.log).

## Executed service and probe commands

Top-level inventory and cycle invocations from `E:\RAG` in Conda `cv` were:

```bash
conda run -n cv python storage/capture_p0_inventory.py
conda run -n cv python storage/run_p0_verification_cycle.py --cycle 1
conda run -n cv python storage/run_p0_verification_cycle.py --cycle 2
```

Both cycles started the service with:

```bash
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh serve
```

Readiness, inference, and validated shutdown used:

```bash
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py wait --timeout 900
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py request storage/models/Nemotron-3.5-Parse/assets/parse-demo.png
wsl.exe -d Ubuntu-24.04 -- python3.12 /mnt/e/RAG/storage/stop_p0_parse_service.py
```

GPU state was captured before inference and after shutdown with `nvidia-smi.exe`; post-shutdown WSL GPU state was captured with `nvidia-smi`. Exact invocations and outputs are in each probe log. The inventory log contains its own complete command list.

## Recorded cycle results

| Observation | Run 1 | Run 2 |
| --- | --- | --- |
| Started / finished | 2026-11-27 14:48:24–15:00:35 +05:30 | 2026-11-27 16:48:31–16:58:48 +05:30 |
| API / engine PID | 310 / 585 | 311 / 480 |
| Readiness | Exit 0; 719.359 s; `/v1/models` returned `nemotron-parse` | Exit 0; 608.078 s; `/v1/models` returned `nemotron-parse` |
| Inference | Exit 0; 6.078 s; HTTP 200 | Exit 0; 4.766 s; HTTP 200 |
| Model / finish reason | `nemotron-parse` / `stop` | `nemotron-parse` / `stop` |
| Prompt / completion / total tokens | 1,760 / 950 / 2,710 | 1,760 / 950 / 2,710 |
| Raw output | 4,750 chars | 4,750 chars; byte-identical to run 1 |
| Raw-output SHA-256 | `ebe277389fe1370323939d8883d7c15fc11a8a5a8315efb1171d62ddab7ad00d` | Same |
| Ready-state VRAM | 10,368 MiB / 12,227 MiB | 10,368 MiB / 12,227 MiB |
| Validated stop / service exit | 0 / 0 | 0 / 0 |
| Post-shutdown WSL GPU | 0 MiB / 12,227 MiB; no running processes | 0 MiB / 12,227 MiB; no running processes |
| Final Windows memory query | 0 MiB / 12,227 MiB | 0 MiB / 12,227 MiB |
| Result status | `passed` | `passed` |

Run 2 began after run 1 had exited and released GPU memory. Readiness durations include model loading, compilation, and CUDA graph capture; request durations are single-request smoke observations, not throughput/SLO benchmarks.

The Windows ready-state `nvidia-smi` process table reports no running processes despite WSL VRAM use. It is not evidence that the Linux engine was absent. The Linux service logs record the actual API/engine PIDs and successful HTTP requests; the shutdown validator inspects `/proc/<pid>/cmdline` before signaling the API process.

## Executed-helper identity

Independent comparison on 2026-11-28 confirmed each preserved copy byte-identical to its executed source:

| Preserved copy | Executed source | SHA-256 |
| --- | --- | --- |
| `capture_inventory.py` | `storage/capture_p0_inventory.py` | `21946ef880682238a0f85271f94a62f4e6fa5f192bf2b13f4ffad9dce179b2a3` |
| `run_verification_cycle.py` | `storage/run_p0_verification_cycle.py` | `f28ba956c82c08e01a6cf54d2faa325f212f3fb5125f3d4a5cbff506e778ed28` |
| `stop_service.py` | `/mnt/e/RAG/storage/stop_p0_parse_service.py` | `25107124665c3c32200c08b3e348dcce51868c5ddb8b22cdfaaf49c56783b955` |

The shutdown validator refuses to signal unless exactly one process matches the pinned venv Python, pinned venv vLLM executable, `serve`, pinned model path, host `127.0.0.1`, and port `8000`. It sends SIGTERM, waits for exit, checks that no matching API remains, and then runs `nvidia-smi`.

## Boundaries

- Input: NVIDIA's public synthetic `assets/parse-demo.png`; no confidential document or P0-T03 representative sample.
- Hosted NIM calls: zero. No hosted credential was used and no NIM quota was consumed.
- HTTP serving: loopback only; Hub and Transformers offline after setup.
- These artifacts prove local compatibility, inference, clean restart, and resource release for this smoke configuration. They do not establish parse quality, overlays, general determinism, concurrency, throughput SLOs, FA3 execution, or production readiness.
- D-P0-01 remains open. P0-T03 supplies representative sample outputs/overlays; P0-T08 records the final gate decision.

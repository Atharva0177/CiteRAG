# P0-T02 — GPU stack proof

Date: 2026-11-24 to 2026-11-28. Branch: `p0-t02-gpu-stack`.

## Scope and decision boundary

This task validates the local GPU compatibility path and explicit smoke procedures. It does not run confidential documents, hosted NIM inference, the P0-T03 digital/scanned/table-heavy sample set, or overlays.

[D-P0-01](../../DECISION.md#d-p0-01) remains **open**. P0-T02 supplies runtime compatibility evidence; P0-T03 supplies representative parse outputs and overlays; P0-T08 records the final configuration and gate decision.

## Hardware and host inventory

Commands were run from `E:\RAG` unless noted. Original setup/smoke console evidence is in [`gpu_smoke.log`](gpu_smoke.log). The original host/Conda inventory was absent from that raw log, so a replacement read-only inventory was captured on 2026-11-27 with exact commands, outputs, and exit codes in [`gpu_verification_2026-11-27/inventory.log`](gpu_verification_2026-11-27/inventory.log). No hosted endpoint was called.

| Component | Observed value |
| --- | --- |
| GPU | NVIDIA GeForce RTX 5070 |
| Reported VRAM | 12,227 MiB in `nvidia-smi`; 12,792,037,376 bytes / 11.914 GiB through existing Windows Torch |
| Compute capability | 12.0 through existing Windows Torch |
| Windows | Windows 11 Pro, build 26300 |
| Windows NVIDIA driver / KMD | 617.42 |
| Windows CUDA UMD | 13.4 |
| Driver model | WDDM |
| WSL | WSL 2, version 2.6.3.0; kernel package 6.6.87.2-1 |
| Distribution | Ubuntu 24.04.1 LTS, x86_64 |
| WSL kernel | 6.6.87.2-microsoft-standard-WSL2 |
| WSL resources | 16 CPUs, 15 GiB RAM, 4 GiB swap; 911 GiB free on `/` and 692 GiB free on `/mnt/e` in the 2026-11-27 replacement inventory |
| WSL NVIDIA interface | NVIDIA-SMI 615.78.05, KMD 617.42, CUDA UMD 13.4; same RTX 5070 visible |
| Initial GPU use | 0 MiB and no running processes in both Windows and WSL `nvidia-smi` inventories |

The Ubuntu distribution initially had Python 3.12.3 but no pip, Torch, vLLM, or Conda. The `python3.12-venv` prerequisite was absent; setup installed it through an explicit WSL root invocation. No Linux NVIDIA display driver was installed.

## Existing Conda environment inventory

Conda `cv` remains the routine application/test environment and was not replaced with the parser serving stack.

```text
Python: 3.12.15
Torch: 2.14.1+cu132
Torch CUDA runtime: 13.2
Transformers: 5.22.1
torch.cuda.is_available(): true
CUDA device count: 1
Device: NVIDIA GeForce RTX 5070
Compute capability: (12, 0)
Total device memory: 12,792,037,376 bytes (11.914 GiB)
vLLM installed: false
Docling installed: false
```

This proves CUDA recognition in the existing Windows environment only. It is not evidence that native Windows vLLM is supported or that the model can serve from this environment.

## Authoritative stack selection

Selected serving path: WSL2 Ubuntu 24.04 with a fresh Python 3.12 virtual environment, separate from Conda `cv`.

| Component | Selected pin/source |
| --- | --- |
| Model | `nvidia/Nemotron-3.5-Parse`, commit `ea2e1fe486bea3e7d0d505df9bafa4ad562407a0` |
| Parser source package | `nemotron-parse` 3.5.0.post7, installed from the pinned model repository |
| vLLM | 0.26.0 |
| Torch / CUDA wheel | 2.11.0+cu130 / CUDA 13.0 |
| Torchvision | 0.26.0+cu130 |
| Transformers | 5.14.1 |
| Hugging Face Hub | 1.24.0 |
| Model dtype | BF16 |
| Initial serving mode | Normal decoding, `NP_VLLM_MTP=0`; one GPU; maximum four sequences |
| Network after setup | `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`; loopback-only HTTP |

Sources consulted:

- NVIDIA's [serving reference](https://huggingface.co/nvidia/Nemotron-3.5-Parse/blob/ea2e1fe486bea3e7d0d505df9bafa4ad562407a0/docs/serving-reference.md) specifies Python 3.12, vLLM 0.26.0, Transformers 5.14.1, Hub 1.24.0, BF16, and the reference serving options. It also documents `NP_VLLM_MTP=0` for normal decoding.
- NVIDIA's [package metadata](https://huggingface.co/nvidia/Nemotron-3.5-Parse/blob/ea2e1fe486bea3e7d0d505df9bafa4ad562407a0/pyproject.toml) constrains Torch, Torchvision, Transformers, and vLLM; the [runtime compatibility record](https://huggingface.co/nvidia/Nemotron-3.5-Parse/blob/ea2e1fe486bea3e7d0d505df9bafa4ad562407a0/reference/model/runtime_compatibility.json) records the GPU-tested reference versions.
- NVIDIA's [resolved inference constraints](https://huggingface.co/nvidia/Nemotron-3.5-Parse/blob/ea2e1fe486bea3e7d0d505df9bafa4ad562407a0/reference/parse_3_5/inference.constraints.txt) supply the transitive lock copied into `apps/parse_service/constraints.txt`. The source-only parser entry is updated from the historical `rc3` entry to current `3.5.0.post7`; every other package entry matches the official file exactly.
- NVIDIA's [Dockerfile](https://huggingface.co/nvidia/Nemotron-3.5-Parse/blob/ea2e1fe486bea3e7d0d505df9bafa4ad562407a0/Dockerfile) independently selects `vllm/vllm-openai:v0.26.0` and BF16 serving.
- [vLLM 0.26.0 installation documentation](https://docs.vllm.ai/en/v0.26.0/getting_started/installation/gpu.html) requires Linux, Python 3.10–3.13, compute capability 7.5 or higher, and at least CUDA 12.8 for Blackwell. It recommends a fresh environment because of Torch/CUDA binary coupling.
- [PyTorch 2.7 release documentation](https://pytorch.org/blog/pytorch-2-7/) establishes official Blackwell wheel support beginning with CUDA 12.8. The selected newer Torch/CUDA combination still requires local RTX 5070 execution proof; this historical minimum is not treated as a model compatibility result.
- [NVIDIA CUDA on WSL guide](https://docs.nvidia.com/cuda/wsl-user-guide/index.html) supports WSL2 with a Windows WDDM driver and explicitly says not to install a Linux display driver inside WSL.

NVIDIA's reference measurements use H100/H200 hardware. They establish version provenance, not RTX 5070 success. Local tensor, model-load, inference, and restart checks are therefore separate acceptance requirements.

## Setup failures and boundaries

The first setup attempt stopped before package installation because Ubuntu lacked `ensurepip`/`python3.12-venv`. Installing that OS prerequisite resolved the failure. The default WSL user had no passwordless sudo, so apt alone ran through `wsl.exe -u root`; parser files remain in the default user's paths.

Two subsequent attempts hit `files.pythonhosted.org` read timeouts while downloading wheels. Pip timeout/retry settings were increased without changing dependency versions, and the populated pip cache was retained. These network failures are not evidence of GPU or model incompatibility.

No Docling or hosted-parse fallback is claimed. Fallback testing is conditional on an actual local-stack blocker. No hosted model endpoint was called and no NIM quota was consumed.

## Final target runtime verification

Setup completed with the pinned model and dependency constraints. `pip check` reported `No broken requirements found.` The final offline package/revision check is preserved in [`gpu_smoke.log`](gpu_smoke.log#L3138-L3161):

| Component | Observed target value |
| --- | --- |
| Python | 3.12.3 |
| Torch | 2.11.0+cu130 |
| Torch CUDA runtime | 13.0 |
| Torchvision | 0.26.0+cu130 |
| Transformers | 5.14.1 |
| Hugging Face Hub | 1.24.0 |
| vLLM | 0.26.0 |
| nemotron-parse | 3.5.0.post7 |
| Ninja | 1.13.2 |
| Model revision marker | `ea2e1fe486bea3e7d0d505df9bafa4ad562407a0` |

The local model directory occupied approximately 2.6 GB after download. The environment and model remain under ignored `storage/`; only reproducible pins, launcher, smoke code, and proof belong in Git.

## Tensor and direct model-load results

The explicit tensor command was:

```bash
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py tensor
```

The target runtime recognized `NVIDIA GeForce RTX 5070`, compute capability `(12, 0)`, and 12,792,037,376 bytes / 11.914 GiB total device memory. BF16 matrix multiplication against identity completed with exact finite results. Allocated and peak CUDA memory were 8,521,216 and 8,523,776 bytes respectively. Raw output: [`gpu_smoke.log`](gpu_smoke.log#L1885-L1923).

The direct model-load command was:

```bash
wsl.exe -d Ubuntu-24.04 -- env HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py model-load
```

The first foreground invocation reached checkpoint loading but hit the 120-second harness limit; no model exception was observed and no process/GPU allocation remained. The extended-background retry exited successfully. It loaded `NemotronParseForConditionalGeneration` and `NemotronParseProcessor` from local files onto `cuda:0` in BF16, with 630,800,496 parameters including shared weights. Allocated and peak memory were both 1,273,626,112 bytes. Raw output: [`gpu_smoke.log`](gpu_smoke.log#L1925-L1952).

## Serving faults and resolutions

The failures below were diagnosed serially. Model, Torch, Transformers, and vLLM versions were not changed to work around them.

| Failure | Evidence and root cause | Resolution/result |
| --- | --- | --- |
| GPU memory policy | vLLM 0.92 default requested 10.96 GiB while 10.76 GiB was free ([log](gpu_smoke.log#L1955-L2082)). | Launcher default changed through TDD to `GPU_MEMORY_UTILIZATION=0.85`, targeting 10.13 GiB. Later starts succeeded. |
| WSL UVA | V2 staged writes raised `RuntimeError: UVA is not available` ([log](gpu_smoke.log#L2088-L2230)). Installed vLLM documents `VLLM_WSL2_ENABLE_PIN_MEMORY=1` for compatible WSL2 kernels; this kernel is 6.6.87.2. | Direct check returned `{'pinned': True, 'uva_available': True}`. Launcher enables the switch; V2 runner was retained ([log](gpu_smoke.log#L2235-L2243)). |
| Missing Python headers | Triton failed on `Python.h: No such file or directory` despite including `/usr/include/python3.12` ([log](gpu_smoke.log#L2240-L2249)). | Explicit WSL root apt invocation installed `python3.12-dev`; `build-essential` was already present ([log](gpu_smoke.log#L2448-L2499)). |
| FlashInfer JIT tools | Sampling failed with `FileNotFoundError: ... 'ninja'` after checkpoint load/CUDA graph capture ([log](gpu_smoke.log#L2500-L2728)). Pinned Ninja was installed in `venv/bin`, but that directory was not on subprocess `PATH`. | Exposed `venv/bin` and existing `/usr/local/cuda/bin`, with `CUDA_HOME=/usr/local/cuda`. Existing toolkit is CUDA 13.1 and supplies standard `lib64` linker layout; Torch runtime remains CUDA 13.0. Standalone GPU sampling JIT passed, then vLLM started ([log](gpu_smoke.log#L2754-L2763)). |

The successful engine reported 1.18 GiB model loading, 8.56 GiB available KV cache, and 448,976 KV-cache tokens at the selected 0.85 utilization. These are engine-reported capacity figures, not a concurrency/load-test result ([log](gpu_smoke.log#L2800-L2824)).

The launcher retains NVIDIA's reference `--attention-config '{"flash_attn_version":3}'`, but this RTX 5070 run did **not** execute FA3. vLLM warned that FA3 is unavailable on this Blackwell platform and selected **FlashAttention 2**; the parser plugin also reported `FA3 AOT scheduler disabled for Parse` ([log](gpu_smoke.log#L2800-L2817)). Acceptance therefore covers the working FA2 fallback, not FA3 support.

## End-to-end inference and clean restart

Two independent clean cycles were captured on 2026-11-27 after proof review. Service output, probe/readiness output, complete response JSON, and result metadata were written to separate files. The artifact index is [`gpu_verification_2026-11-27/README.md`](gpu_verification_2026-11-27/README.md).

Each service was started with:

```bash
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh serve
```

Readiness used the local smoke CLI with `--timeout 900`. Both probes exited 0, returned intact `/v1/models` JSON containing `nemotron-parse`, and the services recorded `GET /v1/models HTTP/1.1 200 OK`. The model was served only at `127.0.0.1:8000`, with Hub/Transformers offline mode and normal decoding (`NP_VLLM_MTP=0`). Speculative DFlash2 decoding was not tested.

Both requests used NVIDIA's public synthetic `assets/parse-demo.png`, not confidential input or P0-T03 samples:

```bash
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py request storage/models/Nemotron-3.5-Parse/assets/parse-demo.png
```

| Observation | Clean run 1 | Clean run 2 after restart |
| --- | --- | --- |
| Artifact set | [`run1_result.json`](gpu_verification_2026-11-27/run1_result.json), [`run1_probe.log`](gpu_verification_2026-11-27/run1_probe.log), [`run1_service.log`](gpu_verification_2026-11-27/run1_service.log) | [`run2_result.json`](gpu_verification_2026-11-27/run2_result.json), [`run2_probe.log`](gpu_verification_2026-11-27/run2_probe.log), [`run2_service.log`](gpu_verification_2026-11-27/run2_service.log) |
| API / engine PID | 310 / 585 | 311 / 480 |
| Readiness | Exit 0; 719.359 s | Exit 0; 608.078 s |
| Inference request | Exit 0; 6.078 s; HTTP 200 | Exit 0; 4.766 s; HTTP 200 |
| Model / finish reason | `nemotron-parse` / `stop` | `nemotron-parse` / `stop` |
| Prompt / completion / total tokens | 1,760 / 950 / 2,710 | 1,760 / 950 / 2,710 |
| Raw output | 4,750 chars; boxes, classes, Markdown, LaTeX table, and chart | 4,750 chars; byte-for-byte identical to run 1 |
| Raw-output SHA-256 | `ebe277389fe1370323939d8883d7c15fc11a8a5a8315efb1171d62ddab7ad00d` | Same |
| Ready-state VRAM | 10,368 MiB / 12,227 MiB | 10,368 MiB / 12,227 MiB |
| Validated stop / service exit | 0 / 0 | 0 / 0 |
| Post-shutdown WSL GPU | 0 MiB / 12,227 MiB; no running processes | 0 MiB / 12,227 MiB; no running processes |
| Final Windows memory query | 0 MiB / 12,227 MiB | 0 MiB / 12,227 MiB |

Complete response bodies are preserved separately in [`run1_response.json`](gpu_verification_2026-11-27/run1_response.json) and [`run2_response.json`](gpu_verification_2026-11-27/run2_response.json). Run 2 started after run 1 had exited and released GPU memory. Identical output is an observed determinism check for this one public input, not a parse-quality or general determinism guarantee. Durations are smoke observations, not throughput/SLO benchmarks.

Before each SIGTERM, [`stop_service.py`](gpu_verification_2026-11-27/stop_service.py) validated exactly one API process against the pinned venv Python/vLLM paths, `serve`, pinned model path, loopback host, and port. It then verified process exit, zero remaining matching API processes, and post-shutdown `nvidia-smi`. Both service background commands exited 0. The Windows ready-state process table does not list the WSL engine; Linux service/probe logs and allocated VRAM provide the process-lifetime evidence.

### Original log disposition

The original [`gpu_smoke.log`](gpu_smoke.log) remains intact as setup and initial-runtime history. Concurrent service/probe appends interleaved and overwrote portions of its restart readiness records and second JSON. Surviving fields recovered from the original session transcript remain labeled as recovered at [`gpu_smoke.log`](gpu_smoke.log#L3055-L3110). They are retained for audit, but the clean 2026-11-27 artifacts above supersede them for restart acceptance. The original 6 MiB post-shutdown observation is historical; the later clean runs independently recorded 0 MiB and no processes.

## Acceptance boundary

- Supported WSL2 path, exact compatible versions, RTX 5070 BF16 execution, direct model load, vLLM inference, repeated inference after restart, and VRAM release are evidenced.
- No unresolved local GPU/model blocker remains for this smoke configuration. Docling and hosted-parse fallback activation were therefore unnecessary and remain untested.
- This task does not establish parse accuracy, overlays, throughput SLOs, concurrency behavior, speculative decoding, FA3 execution, or production readiness.
- P0-T03 digital/scanned/table-heavy samples and overlays remain separate. D-P0-01 remains **open**; P0-T08 records the final configuration/gate decision.

## Offline routine verification — 2026-11-26

Executed from the repository root in Conda `cv`:

```bash
conda run -n cv python scripts/bootstrap.py --check-only
conda run -n cv python scripts/check.py
wsl.exe -d Ubuntu-24.04 -- bash -n apps/parse_service/start.sh
```

Results:

- Runtime versions: Python 3.12.15, Node 24.13.0, npm 11.6.2.
- Ruff: `All checks passed!`.
- Pytest with socket connections blocked: **34 passed in 4.09s**. This includes seven parse-service contract tests and the WSL-symlink checker regression.
- Source credential scan, browser-source server-secret-name check, and direct source whitespace scan: no findings.
- `git diff --check`: passed.
- Parser launcher `bash -n`: exit 0 with no output.
- Checker final line: `Offline checks passed; no hosted model procedure was invoked.`

Negative control used only a fake credential:

```bash
CITERAG_ALLOW_LIVE_NIM=true NVIDIA_API_KEY=not-a-real-credential conda run -n cv python scripts/check.py
```

It exited 1 before lint/tests with `Routine checks forbid live NIM use; run a separately authorized procedure`. The fake credential was not printed.

The public `apps.api` smoke used fixture-only settings and a fake credential. It observed `fixtures_only: True`, `development-only is_authenticated=false`, fixture-only hosted-call denial, log message `credential [REDACTED]`, `context.Authorization: [REDACTED]`, and `context.safe: visible`. Nested `python -c` quotes were mangled by Conda on the first invocation; rerunning the same smoke through Python stdin passed without application changes.

No hosted endpoint was called and no NIM quota was consumed during routine verification.

## Remediation re-verification — 2026-11-28

Fresh commands run from the repository root:

```bash
conda run -n cv python scripts/bootstrap.py --check-only
conda run -n cv python scripts/check.py
wsl.exe -d Ubuntu-24.04 -- bash -n apps/parse_service/start.sh
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python -m pip check
git diff --check
git diff --exit-code -- PRD.md DECISION.md
```

Results:

- Runtime versions: Python 3.12.15, Node 24.13.0, npm 11.6.2.
- Ruff: `All checks passed!`; pytest with sockets blocked: **34 passed in 0.62s**; checker final line: `Offline checks passed; no hosted model procedure was invoked.`
- Parser launcher `bash -n`: exit 0 with no output. Target venv `pip check`: `No broken requirements found.`
- `git diff --check` and the protected-document diff both exited 0. `PRD.md` and `DECISION.md` remain unchanged. Git emitted only LF-to-CRLF working-copy warnings for four tracked files.
- Independent artifact assertions passed for both complete response JSON files, both readiness JSON documents, HTTP 200 records, all readiness/request/stop/service/final-query exit codes, API/engine PID correlation, response metadata, 4,750-character outputs, identical SHA-256 values, ready/post-shutdown VRAM, and FlashAttention 2 selection.
- All three preserved helper copies matched their executed sources byte-for-byte. The inventory contains five command records with five zero exit codes and an exact clarification of its original descriptive Conda-helper label.
- Scoped local links in P0-T02 `TASKS.md`, this proof, and the clean-artifact index all resolve. Planned future-task links were excluded from this check.
- Fresh official-lock comparison: no missing or added entries; only `nemotron-parse` changed from `3.5.0rc3` to `3.5.0.post7`.
- Targeted clean-artifact scan found no provider-key pattern, private-key material, assigned `NVIDIA_API_KEY`, or bearer token.

No hosted endpoint was called and no NIM quota was consumed during remediation or re-verification.


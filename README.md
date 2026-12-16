# CiteRAG

P0-T01 repository bootstrap. Application pipelines are implemented in later phase-gated tasks; this is not a release setup guide.

## Bootstrap

Prerequisites: Conda and nvm (or nvm-windows). From the repository root, use this single setup path:

```bash
conda env create --file environment.yml
nvm install
nvm use
conda run -n cv python scripts/bootstrap.py
conda run -n cv python scripts/check.py
```

If the `cv` environment already exists, start at `nvm install`. The bootstrap command is idempotent; rerun it after dependency-lock changes. It verifies Python 3.12.15, Node 24.13.0, and npm 11.6.2, installs every Python dependency from `requirements-dev.lock` with dependency resolution disabled, and runs `npm ci` against `package-lock.json`.

`scripts/check.py` removes hosted-provider credentials from child processes, disables package/model network access, scans source for credentials, checks browser sources for server-secret names, and runs Ruff, pytest, and Git whitespace checks. Pytest also blocks socket connections through `tests/conftest.py`.

## Local parser GPU environment

P0-T02 uses a separate WSL2 environment; Conda `cv` remains the routine application/test environment. Native Windows vLLM is unsupported. The selected reference stack is Ubuntu 24.04, Python 3.12, Torch 2.11.0+cu130, Transformers 5.14.1, and vLLM 0.26.0. Model source is `nvidia/Nemotron-3.5-Parse` pinned to commit `ea2e1fe486bea3e7d0d505df9bafa4ad562407a0`.

From the repository root, install Ubuntu's venv and Triton host-build prerequisites once, then create the isolated environment and download the public model:

```bash
wsl.exe -d Ubuntu-24.04 -u root -- bash -lc 'apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y python3.12-venv python3.12-dev build-essential'
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh setup
```

Start the loopback-only service with normal decoding (the P0 smoke configuration):

```bash
wsl.exe -d Ubuntu-24.04 -- bash apps/parse_service/start.sh serve
```

The launcher sets Hub/Transformers offline mode after setup. It does not read or use hosted NIM credentials. `NP_VLLM_MTP=0` is the default for this smoke; speculative decoding is not part of P0-T02 acceptance. `GPU_MEMORY_UTILIZATION=0.85` accounts for memory reserved outside WSL on the 12 GB RTX 5070; the reference default of 0.92 requested more memory than was free. `VLLM_WSL2_ENABLE_PIN_MEMORY=1` enables vLLM's documented pinned-memory path on compatible WSL2 kernels; the V2 runner requires UVA. FlashInfer JIT uses the existing WSL CUDA 13.1 toolkit at `/usr/local/cuda` and the lockfile-pinned Ninja binary; Torch's runtime remains CUDA 13.0. Do not install a Linux display driver inside WSL. Stop with Ctrl+C and rerun the same command to verify a clean restart.

In another terminal, run explicit local smokes with the WSL venv Python:

```bash
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py tensor
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py model-load
wsl.exe -d Ubuntu-24.04 -- storage/parse-service/venv/bin/python apps/parse_service/smoke_gpu.py request storage/models/Nemotron-3.5-Parse/assets/parse-demo.png
```

These are separately authorized local model procedures, not routine pytest tests. The request uses NVIDIA's public synthetic model-card image; confidential documents and P0-T03 evaluation samples are not used here.

The P0-T03 digital/scanned-like/table sample procedure, exact live command, and proof contract are documented in [`apps/parse_service/README.md`](apps/parse_service/README.md). Its fixtures and reproducibility rules are in [`tests/fixtures/parse/README.md`](tests/fixtures/parse/README.md).

## Configuration and hosted calls

`config/settings.yaml` contains non-secret defaults. Provider credentials belong only in environment variables, never in YAML, committed fixtures, logs, or browser code. `.env.example` documents the variable names; it is a template, not an auto-loaded file.

Routine development and CI use fixtures only and consume no hosted-model quota. Live calls require a separate authorized procedure, `fixtures_only: false`, explicit live opt-in, a credential, and a recorded reason. P0-T01 implements only the policy boundary, not a hosted client.

### Privacy warning (P0-T07)

Hosted NVIDIA NIM endpoints may record API inputs — the governing terms ([developer.nvidia.com/legal/terms](https://developer.nvidia.com/legal/terms)) contain no express no-retention/no-training clause for API inputs. **Never index confidential documents on the hosted free tier.** Collections flagged `confidential` are blocked from hosted indexing by `config/privacy.yaml` and enforced in code by `apps/api/privacy.py` (`PrivacyPolicy.assert_hosted_allowed`) until a local model path exists. Current terms, quota posture, and evidence: [`docs/provider_terms.md`](docs/provider_terms.md) and [`proof/P0/provider_terms.md`](proof/P0/provider_terms.md).

The pre-P7 identity in `apps/api/identity.py` is a development-only single-user identity. It is not authentication and is rejected in production configuration.

See `tests/fixtures/README.md` for fixture rules and `TASKS.md` for phase gates. Full architecture, service, privacy, and clean-machine release documentation belongs to P7-T05.

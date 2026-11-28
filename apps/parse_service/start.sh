#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
SERVICE_DIR="$ROOT/apps/parse_service"
PYTHON_BIN=${PYTHON_BIN:-python3.12}
PARSE_VENV=${PARSE_VENV:-"$ROOT/storage/parse-service/venv"}
MODEL_REPO=${MODEL_REPO:-"$ROOT/storage/models/Nemotron-3.5-Parse"}
MODEL_REVISION=ea2e1fe486bea3e7d0d505df9bafa4ad562407a0
PARSE_HOST=${PARSE_HOST:-127.0.0.1}
PARSE_PORT=${PARSE_PORT:-8000}
GPU_MEMORY_UTILIZATION=${GPU_MEMORY_UTILIZATION:-0.85}
CUDA_HOME=${CUDA_HOME:-/usr/local/cuda}
export NP_VLLM_MTP=${NP_VLLM_MTP:-0}
export VLLM_WSL2_ENABLE_PIN_MEMORY=${VLLM_WSL2_ENABLE_PIN_MEMORY:-1}
export PIP_TIMEOUT=${PIP_TIMEOUT:-120}
export PIP_RETRIES=${PIP_RETRIES:-10}

if [[ $(uname -s) != "Linux" ]]; then
    printf 'Nemotron Parse and vLLM require Linux; use WSL2 on Windows.\n' >&2
    exit 2
fi

if [[ $PARSE_HOST != "127.0.0.1" && $PARSE_HOST != "localhost" && $PARSE_HOST != "::1" ]]; then
    printf 'PARSE_HOST must be loopback; refusing to expose the unauthenticated service.\n' >&2
    exit 2
fi

setup() {
    "$PYTHON_BIN" -m venv "$PARSE_VENV"
    "$PARSE_VENV/bin/python" -m pip install --upgrade pip==25.0.1
    "$PARSE_VENV/bin/python" -m pip install \
        --extra-index-url https://download.pytorch.org/whl/cu130 \
        --constraint "$SERVICE_DIR/constraints.txt" \
        --requirement "$SERVICE_DIR/requirements.txt"
    mkdir -p "$MODEL_REPO"
    "$PARSE_VENV/bin/hf" download nvidia/Nemotron-3.5-Parse \
        --revision "$MODEL_REVISION" \
        --local-dir "$MODEL_REPO"
    printf '%s\n' "$MODEL_REVISION" > "$MODEL_REPO/.citerag-model-revision"
    "$PARSE_VENV/bin/python" -m pip install --no-deps "$MODEL_REPO"
    "$PARSE_VENV/bin/python" -m pip check
}

serve() {
    if [[ ! -x $PARSE_VENV/bin/vllm ]]; then
        printf 'Parse environment missing; run start.sh setup first.\n' >&2
        exit 2
    fi
    if [[ ! -f $MODEL_REPO/config.json ]]; then
        printf 'Model repository missing; run start.sh setup first.\n' >&2
        exit 2
    fi
    if [[ $(< "$MODEL_REPO/.citerag-model-revision") != "$MODEL_REVISION" ]]; then
        printf 'Model revision does not match the pinned parser source.\n' >&2
        exit 2
    fi

    export HF_HUB_OFFLINE=1
    export TRANSFORMERS_OFFLINE=1
    export CUDA_HOME
    export PATH="$PARSE_VENV/bin:$CUDA_HOME/bin:$PATH"

    exec "$PARSE_VENV/bin/vllm" serve "$MODEL_REPO" \
        --served-model-name nemotron-parse \
        --trust-remote-code \
        --dtype bfloat16 \
        --distributed-executor-backend uni \
        --tensor-parallel-size 1 \
        --data-parallel-size 1 \
        --max-model-len 16384 \
        --max-num-seqs 4 \
        --max-num-batched-tokens 16384 \
        --gpu-memory-utilization "$GPU_MEMORY_UTILIZATION" \
        --no-enable-prefix-caching \
        --limit-mm-per-prompt '{"image":1}' \
        --attention-config '{"flash_attn_version":3}' \
        --chat-template "$MODEL_REPO/chat_template.jinja" \
        --host "$PARSE_HOST" \
        --port "$PARSE_PORT"
}

case ${1:-serve} in
    setup) setup ;;
    serve) serve ;;
    *) printf 'Usage: %s [setup|serve]\n' "$0" >&2; exit 2 ;;
esac

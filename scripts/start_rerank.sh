#!/usr/bin/env bash
# Local Nemotron-3.5-Rerank-8B (NVFP4) service — mirrors start_embed.sh pattern.
# Loopback-only reranker server on port 8002. Not production; explicit start only.
# Memory-tuned (gpu-mem-util 0.4, max-model-len 4096) so it can coexist with
# the embed server on the 12GB card (DECISION.md D-P4-05). Do NOT start while
# the embed server still runs its old 0.85 tuning — re-tune or stop embed first.
#
# Text-only serving: the model card's /rerank caveat is image-placeholder
# specific; the checkpoint ships no reranker_chat_template.jinja, so it is
# generated from the tokenizer on first start (card-recommended method).
set -euo pipefail

VENV=/mnt/e/RAG/storage/rerank-service/venv
MODEL=/mnt/e/RAG/storage/models/Nemotron-3.5-Rerank-8B-NVFP4
PORT="${RERANK_PORT:-8002}"
TEMPLATE="$MODEL/reranker_chat_template.jinja"

if [[ ! -f "$TEMPLATE" ]]; then
  MODEL_PATH="$MODEL" "$VENV/bin/python" - <<'PY'
import os
from pathlib import Path
from transformers import AutoTokenizer

model_path = os.environ["MODEL_PATH"]
template = Path(model_path) / "reranker_chat_template.jinja"
tokenizer = AutoTokenizer.from_pretrained(model_path)
template.write_text(tokenizer.get_chat_template(), encoding="utf-8")
print("wrote", template)
PY
fi

export VLLM_CACHE_ROOT="${VLLM_CACHE_ROOT:-/mnt/e/RAG/storage/rerank-service/.cache/vllm}"
mkdir -p "$VLLM_CACHE_ROOT"

exec "$VENV/bin/vllm" serve "$MODEL" \
  --runner pooling \
  --served-model-name nemotron-3.5-rerank-8b-local \
  --dtype bfloat16 \
  --host 127.0.0.1 \
  --port "$PORT" \
  --gpu-memory-utilization 0.4 \
  --max-model-len 4096 \
  --max-num-seqs 8 \
  --pooler-config '{"seq_pooling_type":"MEAN","use_activation":false}' \
  --chat-template "$TEMPLATE" \
  --chat-template-content-format openai
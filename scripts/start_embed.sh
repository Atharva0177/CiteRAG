#!/usr/bin/env bash
# Local Nemotron-3.5-Embed-8B (NVFP4) service — mirrors apps/parse_service pattern.
# Loopback-only embeddings server on port 8001. Not production; explicit start only.
set -euo pipefail

VENV=/mnt/e/RAG/storage/embed-service/venv
MODEL=/mnt/e/RAG/storage/models/Nemotron-3.5-Embed-8B-NVFP4
PORT="${EMBED_PORT:-8001}"

exec "$VENV/bin/vllm" serve "$MODEL" \
  --served-model-name nemotron-3.5-embed-8b-local \
  --host 127.0.0.1 \
  --port "$PORT" \
  --gpu-memory-utilization 0.85 \
  --max-model-len 8192 \
  --max-num-seqs 8
#!/usr/bin/env bash
# Local Nemotron-3.5-Embed-8B (NVFP4) service — mirrors apps/parse_service pattern.
# Loopback-only embeddings server on port 8001. Not production; explicit start only.
set -euo pipefail

VENV=/mnt/e/RAG/storage/embed-service/venv
MODEL=/mnt/e/RAG/storage/models/Nemotron-3.5-Embed-8B-NVFP4
PORT="${EMBED_PORT:-8001}"

# Coexistence tuning (D-P4-05): the rerank server holds ~5.7GB of the 12227 MiB
# GPU, so embed runs at --gpu-memory-utilization 0.45 (~5502 MiB budget, inside
# the ~5.6GB free) with a 1024-token context. Query embeddings are short
# questions; the standalone 0.85/8192 tuning does not fit next to rerank.
exec "$VENV/bin/vllm" serve "$MODEL" \
  --served-model-name nemotron-3.5-embed-8b-local \
  --host 127.0.0.1 \
  --port "$PORT" \
  --gpu-memory-utilization 0.45 \
  --max-model-len 1024 \
  --max-num-seqs 4
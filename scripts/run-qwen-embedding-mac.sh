#!/usr/bin/env bash
set -euo pipefail

embed_port="${MOST_EMBED_PORT:-13307}"

exec llama-server \
  --hf-repo Qwen/Qwen3-Embedding-4B-GGUF:Q8_0 \
  --alias qwen3-embedding-4b-q8_0 \
  --embedding \
  --pooling last \
  --ctx-size 8192 \
  --parallel 8 \
  --batch-size 512 \
  --ubatch-size 512 \
  --gpu-layers all \
  --host 127.0.0.1 \
  --port "${embed_port}" \
  --metrics

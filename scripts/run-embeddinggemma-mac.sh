#!/usr/bin/env bash
# The library's embedding model (owner, 2026-12-10): EmbeddingGemma-300M, Q8_0 from the llama.cpp team
# (ggml-org/embeddinggemma-300M-GGUF, 334 MB, Gemma Terms of Use). Mean pooling and the model's dense layers
# come from the GGUF itself, so no --pooling here. 768 numbers per vector.
# An input must fit the model's 2048 tokens (a chunk is ~350, a post at most 200 words): 4 slots of 2048 in a context of
# 8192, and the whole input in one micro-batch (the model looks both ways, so one input cannot be split across them).
set -euo pipefail

embed_port="${MOST_EMBED_PORT:-13307}"

exec llama-server \
  --hf-repo ggml-org/embeddinggemma-300M-GGUF:Q8_0 \
  --alias embeddinggemma-300m-q8_0 \
  --embedding \
  --ctx-size 8192 \
  --parallel 4 \
  --batch-size 2048 \
  --ubatch-size 2048 \
  --gpu-layers all \
  --host 127.0.0.1 \
  --port "${embed_port}" \
  --metrics

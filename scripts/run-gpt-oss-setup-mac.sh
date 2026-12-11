#!/usr/bin/env bash
# Library markup model (role `setup`) on a 16 GB Apple Silicon Mac: gpt-oss-20b, ggml-org MXFP4 (12.1 GB).
# Approach 5 of docs/reviews/2026-12-10-markup-speed-bench.md; profile mac-m2-gpt-oss in config.toml.
# Never alongside the embedding server (scripts/run-qwen-embedding-mac.sh): together they do not fit in 16 GB.
set -euo pipefail

setup_port="${MOST_SETUP_PORT:-13308}"
setup_gguf="${MOST_SETUP_GGUF:-$HOME/models/gpt-oss-20b/gpt-oss-20b-MXFP4.gguf}"
parallel="${MOST_SETUP_PARALLEL:-1}"
ctx="${MOST_SETUP_CTX:-8192}"
kv_type="${MOST_SETUP_KV_TYPE:-f16}"
# Mixture-of-experts layers whose experts stay in CPU memory: 0 = all on the GPU. Raise it if Metal
# runs out of memory (16 GB gives the GPU ~10.7 GB by default; the model alone is 12.1 GB).
cpu_moe="${MOST_SETUP_CPU_MOE:-0}"
# 1 = pin the weights in RAM (--load-mode mmap+mlock): on 16 GB with other apps open the CPU-side experts are otherwise
# paged out and read back from disk on every token.
mlock="${MOST_SETUP_MLOCK:-0}"
extra=()
if [[ "$mlock" == "1" ]]; then extra+=(--load-mode mmap+mlock); fi

if [[ ! -f "$setup_gguf" ]]; then
  echo "setup model not found: $setup_gguf" >&2
  echo "download: curl -fL -C - -o \"$setup_gguf\" https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/resolve/main/gpt-oss-20b-MXFP4.gguf" >&2
  echo "sha256: 27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901" >&2
  exit 1
fi

# The chat template (harmony) needs --jinja; the reasoning goes to reasoning_content, the JSON to content.
exec llama-server \
  --model "$setup_gguf" \
  --alias gpt-oss-20b-mxfp4 \
  --jinja \
  --reasoning-format auto \
  --ctx-size "${ctx}" \
  --parallel "${parallel}" \
  --cache-type-k "${kv_type}" \
  --cache-type-v "${kv_type}" \
  --n-cpu-moe "${cpu_moe}" \
  --flash-attn on \
  --gpu-layers all \
  --host 127.0.0.1 \
  --port "${setup_port}" \
  --metrics \
  "${extra[@]}"

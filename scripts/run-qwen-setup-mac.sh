#!/usr/bin/env bash
# Library markup model (role `setup`) on a 16 GB Apple Silicon Mac: Qwen3.8-27B, unsloth UD-IQ3_XXS.
# Never alongside the embedding server (scripts/run-qwen-embedding-mac.sh): together they do not fit in 16 GB.
set -euo pipefail

setup_port="${MOST_SETUP_PORT:-13308}"
setup_gguf="${MOST_SETUP_GGUF:-$HOME/models/qwen3.8-27b/Qwen3.8-27B-UD-IQ3_XXS.gguf}"
# Thinking tokens per section; P2 (2026-12-10) compares 4096, 1024 and thinking off (bench --thinking off).
reasoning_budget="${MOST_SETUP_REASONING_BUDGET:-4096}"
# Sections in flight at once (approach 4, docs/reviews/2026-12-10-markup-speed-bench.md): 4 by default, as
# `parallel = 4` in the profile; 2.07x the sections per minute of one slot. The context is split between the
# slots: 4 x 4K holds prompt + answer without thinking (~1K + ~0.5K tokens), and 16K in q8_0 takes the memory
# of the old single 8K slot in f16. With thinking on: MOST_SETUP_PARALLEL=1 MOST_SETUP_CTX=8192.
parallel="${MOST_SETUP_PARALLEL:-4}"
ctx="${MOST_SETUP_CTX:-16384}"
kv_type="${MOST_SETUP_KV_TYPE:-q8_0}"

if [[ ! -f "$setup_gguf" ]]; then
  echo "setup model not found: $setup_gguf" >&2
  echo "download: curl -fL -C - -o \"$setup_gguf\" https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/main/Qwen3.8-27B-UD-IQ3_XXS.gguf" >&2
  exit 1
fi

# Thinking (when the profile turns it on) is capped by the server; the message makes the model close its
# reasoning and answer.
exec llama-server \
  --model "$setup_gguf" \
  --alias qwen3.8-27b-ud-iq3_xxs \
  --jinja \
  --reasoning-format deepseek \
  --reasoning-budget "${reasoning_budget}" \
  --reasoning-budget-message "Thinking budget reached. Now output only the final JSON object." \
  --ctx-size "${ctx}" \
  --parallel "${parallel}" \
  --cache-type-k "${kv_type}" \
  --cache-type-v "${kv_type}" \
  --flash-attn on \
  --gpu-layers all \
  --host 127.0.0.1 \
  --port "${setup_port}" \
  --metrics

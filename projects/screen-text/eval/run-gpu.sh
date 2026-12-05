#!/usr/bin/env bash
# Run the layer eval on GPU models once the GPU is free. Uses Origin's `lab` (it holds the GPU
# lock, so this never fights the eval queue) and refuses to start if anything holds the GPU.
#
#   eval/run-gpu.sh                      # the default setups below
#   eval/run-gpu.sh qwen4-35b-a3b-q4km   # any `lab list` setup names
#
# Needs eval/out/ from prepare.py (CPU, already run). Writes eval/results/<setup>.summary.json.
set -euo pipefail
cd "$(dirname "$0")/.."
SETUPS=("$@")
[ ${#SETUPS[@]} -eq 0 ] && SETUPS=(qwen3-8-27b-q4-k-m-b11541 qwen4-35b-a3b-q4km)
[ -f eval/out/p1-game.json ] || { echo "run: uv run python eval/prepare.py first"; exit 2; }

gpu_free() {
  lab status --json | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["lock"]["free"] and not d["lab"] else 1)'
}
gpu_free || { echo "The GPU is held (lab status). Not starting."; lab status; exit 3; }

for s in "${SETUPS[@]}"; do
  port=$(lab list --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(next(x['port'] for x in d['setups'] if x['name']=='$s'))")
  model=$(lab list --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(next(x['model_id'] for x in d['setups'] if x['name']=='$s'))")
  echo "== $s on :$port ($model)"
  lab up "$s"
  trap 'lab down' EXIT
  python3 eval/ask.py --url "http://127.0.0.1:$port/v1" --model "$model" --label "$s" --no-think --max-tokens 4096 || echo "ask.py reported failed calls for $s"
  lab down
  trap - EXIT
done

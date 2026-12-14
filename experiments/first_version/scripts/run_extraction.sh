#!/usr/bin/env bash
# Start an Ollama server, run scripts/extract_orders.py against it and stop the server at the end.
# Needs the conda environments "oneaim1" (scripts/setup_env.sh) and "ollama" (the CUDA build).
#
# Usage, from any folder (arguments go to extract_orders.py):
#   bash <repository>/experiments/first_version/scripts/run_extraction.sh --limit 5
#   MODEL=qwen2.5:14b bash <repository>/experiments/first_version/scripts/run_extraction.sh
# As a cluster job: scripts/submit_extraction.sh
#
# TASK_SCRIPT runs another script of this folder instead, see scripts/submit_translation.sh. TASK_PYTHON is its Python.
#
# Settings: MODEL (Ollama model, default qwen2.5:7b), NUM_CTX (context length in tokens, default 16384)
# Outputs: runs/<name>/, logs/ollama-<job>.log

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/extract_orders.py" ] || {
    echo "ERROR: start this script with bash, not sbatch. For a job use scripts/submit_extraction.sh" >&2
    exit 1
}
MODEL=${MODEL:-qwen2.5:7b}
ID=${SLURM_JOB_ID:-$$}

find_in_env() {  # find_in_env <environment> <program>: full path of a program in a conda environment
    local base conda_base=""
    if [ -n "${CONDA_EXE:-}" ]; then conda_base=$(dirname "$(dirname "$CONDA_EXE")"); fi
    for base in "$HOME/.conda" "$conda_base" "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/anaconda3"; do
        if [ -x "$base/envs/$1/bin/$2" ]; then echo "$base/envs/$1/bin/$2"; return; fi
    done
    echo "ERROR: $2 not found in conda environment '$1', check with: conda env list" >&2
    return 1
}
PY=${TASK_PYTHON:-$(find_in_env oneaim1 python)}
OLLAMA=$(find_in_env ollama ollama)
echo "model $MODEL, host $(hostname)"
nvidia-smi --query-gpu=name,memory.total --format=csv || echo "WARNING: no NVIDIA GPU found" >&2

# Ollama server, on its own port because cluster nodes are shared
mkdir -p "$PROJECT/logs"
SERVER_LOG=$PROJECT/logs/ollama-$ID.log
export OLLAMA_HOST=127.0.0.1:$((20000 + ID % 20000))
export OLLAMA_CONTEXT_LENGTH=${NUM_CTX:-16384}   # also read by extract_orders.py
export OLLAMA_NUM_PARALLEL=1                     # more would multiply the memory for the context
export OLLAMA_KEEP_ALIVE=-1                      # keep the model loaded for the whole run
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost

"$OLLAMA" serve > "$SERVER_LOG" 2>&1 &
SERVER=$!
trap 'kill "$SERVER" 2>/dev/null || true' EXIT

ready=""
for _ in $(seq 120); do
    kill -0 "$SERVER" 2>/dev/null || break
    if "$OLLAMA" list > /dev/null 2>&1; then ready=1; break; fi
    sleep 1
done
[ -n "$ready" ] || { echo "ERROR: Ollama did not start, see $SERVER_LOG" >&2; exit 1; }

# Download the model only if it is not in ~/.ollama yet
"$OLLAMA" show "$MODEL" > /dev/null 2>&1 || "$OLLAMA" pull "$MODEL"

# Load the model. SIZE in the output is its memory including the context: it must stay below 24 GB.
"$OLLAMA" run "$MODEL" "Reply with: ok" < /dev/null
STATUS=$("$OLLAMA" ps)
echo "$STATUS"
if ! grep -q "100% GPU" <<< "$STATUS"; then
    echo "WARNING: the model is not completely on the GPU, so this will be slow. See $SERVER_LOG" >&2
    if [ -n "${SLURM_JOB_ID:-}" ] && grep -q "100% CPU" <<< "$STATUS"; then
        echo "ERROR: no GPU used in a cluster job. Is the CUDA build of ollama installed?" >&2
        exit 1
    fi
fi

export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
"$PY" "$PROJECT/scripts/${TASK_SCRIPT:-extract_orders.py}" --model "$MODEL" "$@"

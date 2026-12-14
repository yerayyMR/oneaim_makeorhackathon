# Functions for the other scripts: start and stop the language model with llama.cpp. Use it with: source model.sh
#   start_model medgemma    sets LLAMA_URL and MODEL_NAME
#   stop_model
# Needs RESULTS and AVATAR_HOME. The server only answers to this machine.

LLAMA=$AVATAR_HOME/envs/llamacpp/bin/llama-server
MEDGEMMA=$AVATAR_HOME/models/medgemma-chat-to-excel/model-Q4_K_M.gguf
SERVER=""

gpu_memory() {  # what the model server uses, in MiB
    nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null | awk -F', *' -v p="$SERVER" '$1 == p { print $2 }'
}

start_model() {
    local file port log
    case $1 in
        medgemma) file=$MEDGEMMA MODEL_NAME="fine-tuned MedGemma 27B" ;;
        *) echo "ERROR: unknown model $1" >&2; return 1 ;;
    esac
    [ -x "$LLAMA" ] || { echo "ERROR: llama.cpp is not installed, run: bash final/setup.sh" >&2; return 1; }
    [ -s "$file" ] || { echo "ERROR: the model file is missing: $file" >&2; return 1; }
    mkdir -p "$RESULTS/logs"
    log=$RESULTS/logs/model_$1-${SLURM_JOB_ID:-$$}.log
    port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
    echo "[$(date +%H:%M:%S)] ==> Loading $MODEL_NAME"
    # -c: the longest conversation with its answer needs about 10,000 tokens. -np 1: one question at a time.
    "$LLAMA" -m "$file" --host 127.0.0.1 --port "$port" -ngl 999 -c 16384 -np 1 --flash-attn on \
        --cache-type-k q8_0 --cache-type-v q8_0 --jinja > "$log" 2>&1 &
    SERVER=$!
    trap stop_model EXIT
    export LLAMA_URL=http://127.0.0.1:$port NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost MODEL_NAME
    local ready=""
    for _ in $(seq 600); do
        kill -0 "$SERVER" 2>/dev/null || break
        if curl -sf --noproxy '*' "$LLAMA_URL/health" > /dev/null; then ready=1; break; fi
        sleep 1
    done
    [ -n "$ready" ] || { echo "ERROR: the model did not start, see $log" >&2; tail -15 "$log" >&2; return 1; }
    local memory
    memory=$(gpu_memory)
    echo "$MODEL_NAME is ready. Memory on the graphics card: ${memory:-unknown} MiB"
    if [ -n "$memory" ] && [ "$memory" -lt 5000 ]; then
        echo "ERROR: the model is not on the graphics card, so it would be far too slow. See $log" >&2; return 1
    fi
}

stop_model() {
    [ -n "$SERVER" ] || return 0
    kill "$SERVER" 2>/dev/null || true
    wait "$SERVER" 2>/dev/null || true
    SERVER=""
}

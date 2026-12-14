#!/usr/bin/env bash
# Run scripts/run_extraction.sh as a Slurm job on a GPU. Start this with bash; it calls sbatch itself, with full
# paths, so that it works from any folder.
#
# The partition, gres and exclude defaults below are specific to our cluster.
#
# Usage, from any folder (arguments go to extract_orders.py):
#   bash <repository>/experiments/first_version/scripts/submit_extraction.sh --limit 5                  # quick test, no score
#   bash <repository>/experiments/first_version/scripts/submit_extraction.sh                            # all of train, with score
#   bash <repository>/experiments/first_version/scripts/submit_extraction.sh --split dev                # all of dev, with score
#   MODEL=qwen2.5:14b bash <repository>/experiments/first_version/scripts/submit_extraction.sh --shots 0
#   MODEL=gemma3:27b GRES=gpu:1,gpumem:24G TIME=08:00:00 bash <repository>/experiments/first_version/scripts/submit_extraction.sh
#
# Resumable: after a timeout, submit the same command again. Do not run two jobs with the same settings at once.
#
# Outputs: runs/<name>/, runs/scores.tsv, logs/extraction-<job>.{out,err}, logs/ollama-<job>.log

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/run_extraction.sh" ] || {
    echo "ERROR: start this script with bash, not sbatch" >&2
    exit 1
}
command -v sbatch > /dev/null || {
    echo "ERROR: sbatch not found. Without a cluster, run: bash $PROJECT/scripts/run_extraction.sh" >&2
    exit 1
}

# Quoted, so that arguments with spaces reach the job unchanged
COMMAND="bash $(printf '%q' "$PROJECT/scripts/run_extraction.sh")"
for argument in "$@"; do COMMAND+=" $(printf '%q' "$argument")"; done

export MODEL=${MODEL:-qwen2.5:7b} NUM_CTX=${NUM_CTX:-16384}   # sbatch passes these on to the job
mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name="${TASK:-extraction}" \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/${TASK:-extraction}-%j.out" \
    --error="$PROJECT/logs/${TASK:-extraction}-%j.err" \
    --partition="${PARTITION:-universe,asteroids}" \
    --gres="${GRES:-gpu:1,gpumem:20G}" \
    --exclude=deinosuchus \
    --cpus-per-task=4 \
    --mem="${MEM:-32G}" \
    --time="${TIME:-04:00:00}" \
    --export=ALL \
    --wrap="$COMMAND"

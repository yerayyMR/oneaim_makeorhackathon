#!/usr/bin/env bash
# Chat with the avatar by typing, on a GPU of the cluster. It is a normal Slurm job, so squeue --me shows it, but it
# runs in this terminal. It ends when you type exit, close the terminal, or after one hour.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/chat_avatar.sh

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v srun > /dev/null || { echo "ERROR: srun not found, this needs the cluster" >&2; exit 1; }

export TASK_SCRIPT=avatar_answer.py MODEL=${MODEL:-qwen3:14b}
srun \
    --job-name=avatar_chat \
    --chdir="$PROJECT" \
    --partition="${PARTITION:-universe,asteroids}" \
    --gres="${GRES:-gpu:1,gpumem:20G}" \
    --exclude=deinosuchus \
    --cpus-per-task=4 \
    --mem=32G \
    --time="${TIME:-01:00:00}" \
    --pty bash "$PROJECT/scripts/run_extraction.sh" --chat "$@"

#!/usr/bin/env bash
# Run scripts/prepare_data.sh as a Slurm job. Start this with bash; it calls sbatch itself, with full paths, so that
# it works from any folder.
#
# The partition below is specific to our cluster. Extra arguments go to sbatch and override the settings here.
#
# Usage, from any folder:
#   bash <repository>/scripts/submit_prepare_data.sh
#   bash <repository>/scripts/submit_prepare_data.sh --partition=other
#
# Outputs: data/{train,dev,test}.json, logs/prepare_data-<job>.{out,err}

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/prepare_data.sh" ] || {
    echo "ERROR: start this script with bash, not sbatch" >&2
    exit 1
}
command -v sbatch > /dev/null || {
    echo "ERROR: sbatch not found. Without a cluster, run: bash $PROJECT/scripts/prepare_data.sh" >&2
    exit 1
}

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=prepare_data \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/prepare_data-%j.out" \
    --error="$PROJECT/logs/prepare_data-%j.err" \
    --partition=universe,asteroids \
    --cpus-per-task=2 \
    --mem=8G \
    --time=01:00:00 \
    "$@" \
    --wrap="bash $(printf '%q' "$PROJECT/scripts/prepare_data.sh")"

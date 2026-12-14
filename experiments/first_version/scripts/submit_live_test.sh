#!/usr/bin/env bash
# Run scripts/run_live_test.sh as a Slurm job on a GPU. Start this with bash; it calls sbatch itself.
#
# Usage, from any folder, after final/install/submit_setup_live_avatar.sh has finished:
#   bash <repository>/experiments/first_version/scripts/submit_live_test.sh
#   FACE=1 VOICE=D bash <repository>/experiments/first_version/scripts/submit_live_test.sh   # another face (1-4) and voice (A-E)
#
# Output: runs/avatar/live_test/report.txt, logs/live_test-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/run_live_test.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=live_test \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/live_test-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=4 \
    --mem=48G \
    --time="${TIME:-01:00:00}" \
    --export=ALL \
    --wrap="bash $(printf '%q' "$PROJECT/scripts/run_live_test.sh")"

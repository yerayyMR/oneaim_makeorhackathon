#!/usr/bin/env bash
# Run install/setup_avatar.sh as a Slurm job, without a GPU. Start this with bash; it calls sbatch itself.
#
# Usage, from any folder (extra arguments go to sbatch and override the settings here):
#   bash <repository>/final/install/submit_setup_avatar.sh
#
# Output: logs/setup_avatar-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/install/setup_avatar.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=setup_avatar \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/setup_avatar-%j.out" \
    --partition=universe,asteroids \
    --exclude=deinosuchus \
    --cpus-per-task=4 \
    --mem=16G \
    --time=03:00:00 \
    "$@" \
    --wrap="bash $(printf '%q' "$PROJECT/install/setup_avatar.sh")"

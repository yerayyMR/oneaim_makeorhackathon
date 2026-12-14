#!/usr/bin/env bash
# Make the avatar's clips for the website as a Slurm job on a GPU. Start this with bash; it calls sbatch itself.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_avatar_clips.sh          # Lawrence, D2N093
#   FACE=4 bash <repository>/experiments/first_version/scripts/submit_avatar_clips.sh   # another face, 1 to 4, see runs/avatar/faces
#
# Safe to repeat: only new or changed texts are made again.
# Output: runs/avatar/<patient>/clips/, logs/avatar_clips-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/run_avatar_clips.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
PATIENT=${1:-D2N093}

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=avatar_clips \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/avatar_clips-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=4 \
    --mem=48G \
    --time="${TIME:-03:00:00}" \
    --export=ALL \
    --wrap="bash $(printf '%q' "$PROJECT/scripts/run_avatar_clips.sh") $(printf '%q' "$PATIENT")"

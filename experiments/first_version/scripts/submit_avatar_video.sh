#!/usr/bin/env bash
# Make the explainer video of one patient as a Slurm job on a GPU. Start this with bash; it calls sbatch itself.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_avatar_video.sh                  # Lawrence, D2N093
#   FACE=2 SPEAKER=Aiden bash <repository>/experiments/first_version/scripts/submit_avatar_video.sh D2N093
#
# FACE is 1 to 4, see runs/avatar/faces. Output: runs/avatar/<patient>/video.mp4, logs/avatar_video-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/run_avatar_video.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
PATIENT=${1:-D2N093}
[ -s "$PROJECT/runs/avatar/$PATIENT/video_text.txt" ] ||
    { echo "ERROR: runs/avatar/$PATIENT/video_text.txt is missing" >&2; exit 1; }

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=avatar_video \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/avatar_video-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=4 \
    --mem=48G \
    --time="${TIME:-01:00:00}" \
    --export=ALL \
    --wrap="bash $(printf '%q' "$PROJECT/scripts/run_avatar_video.sh") $(printf '%q' "$PATIENT")"

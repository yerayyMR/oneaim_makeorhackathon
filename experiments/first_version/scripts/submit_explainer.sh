#!/usr/bin/env bash
# Make the explainer video with moving slides as a Slurm job on a GPU. Start this with bash; it calls sbatch itself.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_explainer.sh                    # Lawrence, D2N093
#   FACE=1 VOICE=D bash <repository>/experiments/first_version/scripts/submit_explainer.sh     # another face (1-4) and voice (A, B, D or E)
#   VERSION=empathetic FACE=4 VOICE=A bash <repository>/experiments/first_version/scripts/submit_explainer.sh    # text: web/video_<patient>_empathetic.json
#   AUDIO=only VERSION=... bash <repository>/experiments/first_version/scripts/submit_explainer.sh               # only voice.wav, to listen to it first
#   AUDIO=keep VERSION=... bash <repository>/experiments/first_version/scripts/submit_explainer.sh               # then the video with that same voice
#   AFTER=412345 bash <repository>/experiments/first_version/scripts/submit_explainer.sh       # wait until this job has ended, even if it fails
#
# Output: runs/avatar/<patient>/explainer_face<FACE>_voice<VOICE>[_<VERSION>]/video.mp4, logs/explainer-<job>.out
# A finished video is never overwritten, unless OVERWRITE=1 is set.

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/run_explainer.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
PATIENT=${1:-D2N093}
TEXT=web/video_$PATIENT${VERSION:+_$VERSION}.json
# With AFTER, the other job may still have to write the text. run_explainer.sh checks again.
[ -s "$PROJECT/$TEXT" ] || [ -n "${AFTER:-}" ] || { echo "ERROR: $TEXT is missing" >&2; exit 1; }
VIDEO=runs/avatar/$PATIENT/explainer_face${FACE:-2}_voice${VOICE:-A}${VERSION:+_$VERSION}/video.mp4
[[ ${AUDIO:-} =~ ^(only|keep)?$ ]] || { echo "ERROR: AUDIO must be only or keep" >&2; exit 1; }
[ ! -e "$PROJECT/$VIDEO" ] || [ -n "${OVERWRITE:-}" ] || { echo "ERROR: $VIDEO exists. Use another VERSION, or OVERWRITE=1" >&2; exit 1; }

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=explainer \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/explainer-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=6 \
    --mem=48G \
    --time="${TIME:-03:00:00}" \
    ${AFTER:+--dependency=afterany:$AFTER} \
    --export=ALL \
    --wrap="bash $(printf '%q' "$PROJECT/scripts/run_explainer.sh") $(printf '%q' "$PATIENT")"

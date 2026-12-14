#!/usr/bin/env bash
# Only the last step of scripts/run_explainer.sh, as a Slurm job without a GPU: put the moving slides and the avatar
# together. For example after a change in scripts/avatar_slides.py, or if the job stopped after the avatar was made.
# Start this with bash; it calls sbatch itself.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_slides.sh <folder with timings.json> [video of the avatar]
#
# Without a second argument, it uses avatar.mp4 in the folder. Output: <folder>/video.mp4, logs/slides-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/avatar_slides.py" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
[ $# -ge 1 ] || { echo "ERROR: give the folder, see the top of this script" >&2; exit 1; }
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
FOLDER=$(realpath "$1")
AVATAR=$(realpath "${2:-$FOLDER/avatar.mp4}")
for file in "$FOLDER"/{timings.json,voice.wav,captions.srt} "$AVATAR"; do
    [ -s "$file" ] || { echo "ERROR: $file is missing" >&2; exit 1; }
done

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
# First a new file, so that an older video is only replaced if everything worked.
COMMAND=$(printf '%q ' python "$PROJECT/scripts/avatar_slides.py" --folder "$FOLDER" --avatar "$AVATAR" --output "$FOLDER/new.mp4")
COMMAND+=$(printf '&& mv %q %q && ls -lh %q && echo Done.' "$FOLDER/new.mp4" "$FOLDER/video.mp4" "$FOLDER/video.mp4")
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
# The environment "voice" has no ffmpeg, so the one of "face" comes second.
export PATH="$AVATAR_HOME/envs/voice/bin:$AVATAR_HOME/envs/face/bin:$PATH"
sbatch \
    --job-name=slides \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/slides-%j.out" \
    --partition="${PARTITION:-universe,asteroids}" \
    --exclude=deinosuchus \
    --cpus-per-task=6 \
    --mem=8G \
    --time="${TIME:-00:30:00}" \
    --export=ALL \
    --wrap="$COMMAND"

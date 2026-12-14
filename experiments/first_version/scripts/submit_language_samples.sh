#!/usr/bin/env bash
# Speak short German and Spanish texts with the voices A and B as a Slurm job on a GPU, to judge the accent by ear.
# Start this with bash.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_language_samples.sh
#   CALM=1 bash <repository>/experiments/first_version/scripts/submit_language_samples.sh         # only Spanish with voice A, in four calmer tones
#   ONLY_SPEED=1 bash <repository>/experiments/first_version/scripts/submit_language_samples.sh   # existing files, here and without a GPU: some seconds
#
# Output: runs/avatar/language_samples/*.wav and texts.txt, logs/languages-<job>.out
#         runs/avatar/language_samples/same_speed/*.wav: all sentences at the same speed, use these to compare
#         With CALM=1: the same in runs/avatar/language_samples/spanish_calm/

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/avatar_language_samples.py" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export PATH="$AVATAR_HOME/envs/voice/bin:$AVATAR_HOME/envs/face/bin:$PATH"   # only "face" has ffmpeg
FOLDER=$PROJECT/runs/avatar/language_samples${CALM:+/spanish_calm}
if [ -n "${ONLY_SPEED:-}" ]; then
    python "$PROJECT/scripts/avatar_language_samples.py" --folder "$FOLDER" --only-speed
    exit
fi

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=languages \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/languages-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=4 \
    --mem=32G \
    --time="${TIME:-00:30:00}" \
    --export=ALL \
    --wrap="$(printf '%q ' "$AVATAR_HOME/envs/voice/bin/python" "$PROJECT/scripts/avatar_language_samples.py" \
        --models "$AVATAR_HOME/models" --folder "$FOLDER" ${CALM:+--calm})"

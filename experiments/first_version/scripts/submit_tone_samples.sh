#!/usr/bin/env bash
# Speak the same difficult news in six tones as a Slurm job on a GPU, to choose one by ear. Start this with bash.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_tone_samples.sh            # voice A
#   VOICE=B bash <repository>/experiments/first_version/scripts/submit_tone_samples.sh    # the other voice that follows instructions
#
# Output: runs/avatar/tones_voice<VOICE>/tone_*.wav and tones.txt, logs/tones-<job>.out

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/avatar_tone_samples.py" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
VOICE=${VOICE:-A}
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

mkdir -p "$PROJECT/logs"   # Slurm cannot write the logs if the folder does not exist
sbatch \
    --job-name=tones \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --output="$PROJECT/logs/tones-%j.out" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=4 \
    --mem=32G \
    --time="${TIME:-00:30:00}" \
    --export=ALL \
    --wrap="$(printf '%q ' "$AVATAR_HOME/envs/voice/bin/python" "$PROJECT/scripts/avatar_tone_samples.py" \
        --models "$AVATAR_HOME/models" --folder "$PROJECT/runs/avatar/tones_voice$VOICE" --voice "$VOICE")"

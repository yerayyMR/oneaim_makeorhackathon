#!/usr/bin/env bash
# Make the avatar's clips for the website. Needs a GPU. Normally started by scripts/submit_avatar_clips.sh
# Clips that are already there with the same text, face and voice are kept.
#
# Output: runs/avatar/<patient>/clips/

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATIENT=${1:-D2N093}
FACE=${FACE:-3}
SPEAKER=${SPEAKER:-Ryan}
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
FACES=$PROJECT/runs/avatar/faces
WORK=$AVATAR_HOME/work/clips-$PATIENT-${SLURM_JOB_ID:-$$}
VOICE_BIN=$AVATAR_HOME/envs/voice/bin
FACE_BIN=$AVATAR_HOME/envs/face/bin

[ -f "$AVATAR_HOME/envs/face/.finished" ] || { echo "ERROR: run final/install/setup_avatar.sh first" >&2; exit 1; }
[ -s "$FACES/face_$FACE.png" ] || { echo "ERROR: $FACES/face_$FACE.png is missing" >&2; exit 1; }

export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
export TORCH_HOME=$AVATAR_HOME/cache/torch HF_HOME=$AVATAR_HOME/cache/huggingface
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # everything runs on this machine
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
mkdir -p "$WORK/results" "$WORK/final"
trap 'rm -rf "$WORK"' EXIT

clips() {
    "$VOICE_BIN/python" "$PROJECT/scripts/avatar_clips.py" "$1" \
        --patient "$PATIENT" --look "face_$FACE $SPEAKER" --work "$WORK"
}
TODO=$(clips todo)
# A smaller picture than in the video, because every frame is processed one by one
"$FACE_BIN/ffmpeg" -y -v error -i "$FACES/face_$FACE.png" -vf scale=640:640:flags=lanczos "$WORK/face.png"

if [ "$TODO" -gt 0 ]; then
    step "[1/3] Voice for $TODO clips"
    PATH="$VOICE_BIN:$PATH" python "$PROJECT/scripts/avatar_voice.py" --clips "$WORK/texts.json" \
        --folder "$WORK" --faces "$FACES" --models "$AVATAR_HOME/models" --speaker "$SPEAKER"

    step "[2/3] Moving mouth, with face_$FACE.png"
    # The message about "save_dir_full" after each clip is normal, see run_avatar_video.sh
    (cd "$AVATAR_HOME/MuseTalk" && PATH="$FACE_BIN:$PATH" python -m scripts.inference \
        --inference_config "$WORK/config.yaml" --result_dir "$WORK/results" --version v15 --use_saved_coord \
        --unet_model_path ./models/musetalkV15/unet.pth --unet_config ./models/musetalkV15/musetalk.json \
        --whisper_dir ./models/whisper --use_float16 --batch_size 16 --fps 25)
fi

step "[3/3] Check"
length() { "$FACE_BIN/ffprobe" -v error -show_entries format=duration -of csv=p=0 "$1"; }
for sound in "$WORK"/*.wav; do
    [ -e "$sound" ] || continue
    name=$(basename "$sound" .wav)
    made=$WORK/results/v15/$name.mp4
    [ -s "$made" ] || { echo "no video for $name"; continue; }
    awk -v a="$(length "$made")" -v b="$(length "$sound")" 'BEGIN { d = a - b; exit !(d < 1 && d > -1) }' ||
        { echo "wrong length for $name"; continue; }
    "$FACE_BIN/ffmpeg" -y -v error -i "$made" -c copy -movflags +faststart "$WORK/final/$name.mp4"
done
clips finish
cp "$WORK/face.png" "$PROJECT/runs/avatar/$PATIENT/clips/face.png"
du -sh "$PROJECT/runs/avatar/$PATIENT/clips"
step "Done."

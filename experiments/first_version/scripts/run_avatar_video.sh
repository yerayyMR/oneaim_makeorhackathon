#!/usr/bin/env bash
# Make the explainer video of one patient: voice (Qwen3-TTS), face (SDXL) and moving mouth (MuseTalk).
# Needs a GPU and final/install/setup_avatar.sh. Normally started by scripts/submit_avatar_video.sh
#
# Input:  runs/avatar/<patient>/video_text.txt, one sentence per line, checked by a person
# Output: runs/avatar/<patient>/video.mp4, voice.wav, captions.srt, and runs/avatar/faces/

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATIENT=${1:-D2N093}
FACE=${FACE:-1}
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
FOLDER=$PROJECT/runs/avatar/$PATIENT
FACES=$PROJECT/runs/avatar/faces
WORK=$AVATAR_HOME/work/$PATIENT-${SLURM_JOB_ID:-$$}

[ -s "$FOLDER/video_text.txt" ] || { echo "ERROR: $FOLDER/video_text.txt is missing" >&2; exit 1; }
[ -f "$AVATAR_HOME/envs/face/.finished" ] || { echo "ERROR: run final/install/setup_avatar.sh first" >&2; exit 1; }

export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
export TORCH_HOME=$AVATAR_HOME/cache/torch HF_HOME=$AVATAR_HOME/cache/huggingface
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # everything runs on this machine
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }

step "[1/3] Face and voice"
PATH="$AVATAR_HOME/envs/voice/bin:$PATH" python "$PROJECT/scripts/avatar_voice.py" \
    --folder "$FOLDER" --faces "$FACES" --models "$AVATAR_HOME/models" --speaker "${SPEAKER:-Ryan}"

step "[2/3] Moving mouth, with face_$FACE.png"
mkdir -p "$WORK/results"
trap 'rm -rf "$WORK"' EXIT
cp "$FACES/face_$FACE.png" "$WORK/face.png"
cp "$FOLDER/voice.wav" "$WORK/voice.wav"
cat > "$WORK/config.yaml" <<YAML
task_0:
  video_path: "$WORK/face.png"
  audio_path: "$WORK/voice.wav"
  result_name: "video.mp4"
YAML
export PATH="$AVATAR_HOME/envs/face/bin:$PATH"
# MuseTalk always ends with an error message about "save_dir_full" for a still image, after the video is finished.
# It also hides real errors, so we check the video itself below.
(cd "$AVATAR_HOME/MuseTalk" && python -m scripts.inference \
    --inference_config "$WORK/config.yaml" --result_dir "$WORK/results" --version v15 \
    --unet_model_path ./models/musetalkV15/unet.pth --unet_config ./models/musetalkV15/musetalk.json \
    --whisper_dir ./models/whisper --use_float16 --batch_size 16 --fps 25)
RESULT=$WORK/results/v15/video.mp4
[ -s "$RESULT" ] || { echo "ERROR: MuseTalk made no video, see the messages above" >&2; exit 1; }

step "[3/3] Captions and check"
ffmpeg -y -v error -i "$RESULT" -i "$FOLDER/captions.srt" -map 0:v -map 0:a -map 1 \
    -c:v copy -c:a copy -c:s mov_text -metadata:s:s:0 language=eng \
    -metadata comment="AI-generated person and voice. Not medical advice." -movflags +faststart "$WORK/final.mp4"
length() { ffprobe -v error -show_entries format=duration -of csv=p=0 "$1"; }
VIDEO=$(length "$WORK/final.mp4") VOICE=$(length "$FOLDER/voice.wav")
awk -v a="$VIDEO" -v b="$VOICE" 'BEGIN { d = a - b; exit !(d < 1 && d > -1) }' ||
    { echo "ERROR: the video has $VIDEO s, but the voice $VOICE s" >&2; exit 1; }
mv "$WORK/final.mp4" "$FOLDER/video.mp4"
ls -lh "$FOLDER/video.mp4"
step "Done. Video of $VIDEO seconds"

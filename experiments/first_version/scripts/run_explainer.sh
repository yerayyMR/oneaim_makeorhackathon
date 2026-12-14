#!/usr/bin/env bash
# Make the explainer video of one patient: moving slides, with a small speaking avatar beside them.
# Needs a GPU and final/install/setup_avatar.sh. Normally started by scripts/submit_explainer.sh
#
# The avatar is made with FlashHead (final/install/setup_live_avatar.sh). If that is not installed or fails, MuseTalk is
# used instead, where only the mouth moves. So there is a video in any case.
#
# Input:  web/video_<patient>.json, checked by a person. With VERSION=empathetic: web/video_<patient>_empathetic.json
# Output: runs/avatar/<patient>/explainer_face<FACE>_voice<VOICE>/video.mp4. A version has its own folder, with
#         _<VERSION> at the end. A finished video is never overwritten, unless OVERWRITE=1 is set.
# AUDIO=only stops after the voice. AUDIO=keep makes the video with the voice that is already in the folder.

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATIENT=${1:-D2N093}
FACE=${FACE:-2}
VOICE=${VOICE:-A}
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
MODELS=$AVATAR_HOME/models
VERSION=${VERSION:-}
TEXT=$PROJECT/web/video_$PATIENT${VERSION:+_$VERSION}.json
FACES=$PROJECT/runs/avatar/live_test
FOLDER=$PROJECT/runs/avatar/$PATIENT/explainer_face${FACE}_voice$VOICE${VERSION:+_$VERSION}
WORK=$AVATAR_HOME/work/explainer-$PATIENT-${SLURM_JOB_ID:-$$}

[ -s "$TEXT" ] || { echo "ERROR: $TEXT is missing" >&2; exit 1; }
[ ! -e "$FOLDER/video.mp4" ] || [ -n "${OVERWRITE:-}" ] || { echo "ERROR: $FOLDER/video.mp4 exists. Use another VERSION, or OVERWRITE=1" >&2; exit 1; }
[ -f "$AVATAR_HOME/envs/face/.finished" ] || { echo "ERROR: run final/install/setup_avatar.sh first" >&2; exit 1; }

export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
export TORCH_HOME=$AVATAR_HOME/cache/torch HF_HOME=$AVATAR_HOME/cache/huggingface
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # everything runs on this machine
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
mkdir -p "$FOLDER" "$WORK/results"
trap 'rm -rf "$WORK"' EXIT

in_env() { local name=$1; shift; PATH="$AVATAR_HOME/envs/$name/bin:$PATH" "$@"; }
length() { in_env face ffprobe -v error -show_entries format=duration -of csv=p=0 "$1"; }
complete() {   # is there a video, and is it as long as the voice?
    [ -s "$1" ] || return 1
    awk -v a="$(length "$1")" -v b="$(length "$FOLDER/voice.wav")" 'BEGIN { d = a - b; exit !(d > -2 && d < 3) }'
}

AUDIO=${AUDIO:-}
if [ "$AUDIO" = keep ]; then
    [ -s "$FOLDER/voice.wav" ] && [ -s "$FOLDER/timings.json" ] || { echo "ERROR: no voice in $FOLDER yet. Use AUDIO=only first" >&2; exit 1; }
    [ "$FOLDER/timings.json" -nt "$TEXT" ] || { echo "ERROR: $TEXT has changed since the voice was made. Leave out AUDIO=keep" >&2; exit 1; }
fi

if [ "$AUDIO" != only ]; then
    step "[1/4] Faces"
    in_env voice python "$PROJECT/scripts/avatar_voice_samples.py" --models "$MODELS" --folder "$FACES" --only-faces
    cp "$FACES/face_$FACE.png" "$WORK/face.png"
fi

if [ "$AUDIO" = keep ]; then
    step "[2/4] Voice: keeping the one in $FOLDER"
else
    step "[2/4] Voice"
    # The environment "voice" has no ffmpeg, so the one of "face" comes second.
    PATH="$AVATAR_HOME/envs/voice/bin:$AVATAR_HOME/envs/face/bin:$PATH" python "$PROJECT/scripts/avatar_narration.py" --text "$TEXT" --models "$MODELS" --folder "$FOLDER" --voice "$VOICE"
fi
if [ "$AUDIO" = only ]; then
    ls -lh "$FOLDER/voice.wav"
    step "Done, only the voice. $(length "$FOLDER/voice.wav") seconds"
    exit 0
fi
cp "$FOLDER/voice.wav" "$WORK/voice.wav"

flashhead() {
    # FlashHead first optimises itself for the GPU for more than 10 minutes. That only pays off for live answers.
    cd "$AVATAR_HOME/FlashHead" &&
        TORCHDYNAMO_DISABLE=1 in_env live timeout 45m python generate_video.py --ckpt_dir "$MODELS/flashhead" --wav2vec_dir "$MODELS/wav2vec2" \
            --model_type "$1" --cond_image "$WORK/face.png" --audio_path "$WORK/voice.wav" \
            --audio_encode_mode stream --save_file "$WORK/avatar_$1.mp4"
}
musetalk() {
    # MuseTalk always ends with an error message about "save_dir_full" for a still image, after the video is finished.
    printf 'task_0:\n  video_path: "%s"\n  audio_path: "%s"\n  result_name: "avatar.mp4"\n' \
        "$WORK/face.png" "$WORK/voice.wav" > "$WORK/config.yaml"
    cd "$AVATAR_HOME/MuseTalk" &&
        in_env face timeout 45m python -m scripts.inference \
            --inference_config "$WORK/config.yaml" --result_dir "$WORK/results" --version v15 \
            --unet_model_path ./models/musetalkV15/unet.pth --unet_config ./models/musetalkV15/musetalk.json \
            --whisper_dir ./models/whisper --use_float16 --batch_size 16 --fps 25
}

AVATAR=""
if [ -f "$AVATAR_HOME/envs/live/.finished" ]; then
    for kind in pro lite; do
        step "[3/4] Avatar with FlashHead $kind"
        (flashhead "$kind") > "$FOLDER/flashhead_$kind.log" 2>&1 || true
        if complete "$WORK/avatar_$kind.mp4"; then AVATAR=$WORK/avatar_$kind.mp4; MADE_WITH="FlashHead $kind"; break; fi
        echo "WARNING: FlashHead $kind made no complete video:"; tail -15 "$FOLDER/flashhead_$kind.log"
    done
else
    echo "WARNING: FlashHead is not installed"
fi
if [ -z "$AVATAR" ]; then
    step "[3/4] Avatar with MuseTalk: only the mouth moves"
    (musetalk) > "$FOLDER/musetalk.log" 2>&1 || true
    AVATAR=$WORK/results/v15/avatar.mp4 MADE_WITH=MuseTalk
    if ! complete "$AVATAR"; then
        echo "WARNING: MuseTalk made no complete video either:"; tail -15 "$FOLDER/musetalk.log"
        # Better slides with the voice and a still picture than no video.
        AVATAR=$WORK/still.mp4 MADE_WITH="a still picture"
        in_env face ffmpeg -y -v error -loop 1 -t 1 -i "$WORK/face.png" -vf scale=512:512 -r 25 -pix_fmt yuv420p "$AVATAR"
    fi
fi

step "[4/4] Slides"
# The environment "voice" has no ffmpeg, so the one of "face" comes second.
PATH="$AVATAR_HOME/envs/voice/bin:$AVATAR_HOME/envs/face/bin:$PATH" python "$PROJECT/scripts/avatar_slides.py" \
    --folder "$FOLDER" --avatar "$AVATAR" --output "$WORK/final.mp4"
complete "$WORK/final.mp4" || { echo "ERROR: the video is not as long as the voice" >&2; exit 1; }
cp "$AVATAR" "$FOLDER/avatar.mp4"
cp "$WORK/final.mp4" "$FOLDER/video.mp4"
ls -lh "$FOLDER/video.mp4"
step "Done. $(length "$FOLDER/video.mp4") seconds, avatar made with $MADE_WITH"

#!/usr/bin/env bash
# The video of one run: the voice, the moving avatar and the slides. Then the recordings for the questions that the page offers. Started by prepare.sh, after run_texts.sh.
# Usage: bash make_video.sh <pipeline> <patient>
#
# The face is made with FlashHead. If that fails, MuseTalk is used instead, where only the mouth moves.
# Every sentence gets the same speaking speed, see avatar_narration.py. If that is not possible, there is no video.
# Input: video_text.json. Output: video/video.mp4, video/captions.srt, video/speed.json and a part of report.txt

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"
use_run "$1" "$2"
MODELS=$AVATAR_HOME/models
TEXT=$RESULTS/video_text.json
FOLDER=$RESULTS/video
WORK=$AVATAR_HOME/work/pipelines_v2-$1-$2-${SLURM_JOB_ID:-$$}

[ -s "$TEXT" ] || { echo "ERROR: $TEXT is missing" >&2; exit 1; }
[ ! -e "$FOLDER/video.mp4" ] || { echo "ERROR: $FOLDER/video.mp4 exists already" >&2; exit 1; }
export TORCH_HOME=$AVATAR_HOME/cache/torch HF_HOME=$AVATAR_HOME/cache/huggingface
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
mkdir -p "$FOLDER" "$WORK/results"
trap 'rm -rf "$WORK"' EXIT
cp "$PIPELINES/shared/face_$FACE.png" "$WORK/face.png"

in_env() { local name=$1; shift; PATH="$AVATAR_HOME/envs/$name/bin:$PATH" "$@"; }
# The environment "voice" has no ffmpeg, so the one of "face" comes second.
with_ffmpeg() { PATH="$AVATAR_HOME/envs/voice/bin:$AVATAR_HOME/envs/face/bin:$PATH" "$@"; }
length() { in_env face ffprobe -v error -show_entries format=duration -of csv=p=0 "$1"; }
complete() {   # is there a video, and is it as long as the voice?
    [ -s "$1" ] || return 1
    awk -v a="$(length "$1")" -v b="$(length "$FOLDER/voice.wav")" 'BEGIN { d = a - b; exit !(d > -2 && d < 3) }'
}

step "[1/4] Voice"
with_ffmpeg python "$SCRIPTS/avatar_narration.py" --text "$TEXT" --models "$MODELS" --folder "$FOLDER" --voice "$VOICE"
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
        step "[2/4] Avatar with FlashHead $kind"
        (flashhead "$kind") > "$FOLDER/flashhead_$kind.log" 2>&1 || true
        if complete "$WORK/avatar_$kind.mp4"; then AVATAR=$WORK/avatar_$kind.mp4; MADE_WITH="FlashHead $kind"; break; fi
        echo "WARNING: FlashHead $kind made no complete video:"; tail -15 "$FOLDER/flashhead_$kind.log"
    done
else
    echo "WARNING: FlashHead is not installed"
fi
if [ -z "$AVATAR" ]; then
    step "[2/4] Avatar with MuseTalk: only the mouth moves"
    (musetalk) > "$FOLDER/musetalk.log" 2>&1 || true
    AVATAR=$WORK/results/v15/avatar.mp4 MADE_WITH=MuseTalk
    if ! complete "$AVATAR"; then
        echo "WARNING: MuseTalk made no complete video either:"; tail -15 "$FOLDER/musetalk.log"
        # Better slides with the voice and a still picture than no video.
        AVATAR=$WORK/still.mp4 MADE_WITH="a still picture"
        in_env face ffmpeg -y -v error -loop 1 -t 1 -i "$WORK/face.png" -vf scale=512:512 -r 25 -pix_fmt yuv420p "$AVATAR"
    fi
fi

step "[3/4] Slides"
with_ffmpeg python "$SCRIPTS/avatar_slides.py" --folder "$FOLDER" --avatar "$AVATAR" --output "$WORK/final.mp4"
complete "$WORK/final.mp4" || { echo "ERROR: the video is not as long as the voice" >&2; exit 1; }
cp "$WORK/final.mp4" "$FOLDER/video.new.mp4"
mv "$FOLDER/video.new.mp4" "$FOLDER/video.mp4"
ls -lh "$FOLDER/video.mp4"
step "Done. $(length "$FOLDER/video.mp4") seconds, avatar made with $MADE_WITH"

step "[4/4] Voice and face for the questions that the page offers, in English, German and Spanish"
# The video is ready, so a problem here does not spoil it: the website then makes these recordings at its first start.
"$PYTHON" "$SCRIPTS/avatar_website.py" --model none --home "$AVATAR_HOME" --face "$FACE" --voice "$VOICE" --only-record ||
    echo "WARNING: not all recordings were made. The first start of the website makes the rest and takes some minutes longer."
step "Finished"

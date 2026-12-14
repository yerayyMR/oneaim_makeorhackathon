#!/usr/bin/env bash
# Test: how natural do the new voices and FlashHead look and sound, and are they fast enough for live answers?
# Needs a GPU and final/install/setup_live_avatar.sh. Normally started by scripts/submit_live_test.sh
#
# Output: runs/avatar/live_test/ with voices, faces, video_lite.mp4, video_pro.mp4 and report.txt

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
FOLDER=$PROJECT/runs/avatar/live_test
FACE=${FACE:-2}
VOICE=${VOICE:-A}
[ -f "$AVATAR_HOME/envs/live/.finished" ] || { echo "ERROR: run final/install/setup_live_avatar.sh first" >&2; exit 1; }

export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
export HF_HOME=$AVATAR_HOME/cache/huggingface HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # all on this machine
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
GPU=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)
mkdir -p "$FOLDER"

step "[1/3] Faces and voices"
PATH="$AVATAR_HOME/envs/voice/bin:$PATH" python "$PROJECT/scripts/avatar_voice_samples.py" \
    --models "$AVATAR_HOME/models" --folder "$FOLDER"
{ echo "Test on $GPU"; echo; echo "VOICES (more than 1.00 is needed for live answers)"; cat "$FOLDER/voices.txt"
  echo; echo "VIDEO (25 frames per second are needed for live answers)"; } > "$FOLDER/report.txt"

export PATH="$AVATAR_HOME/envs/live/bin:$PATH"
number=1
for kind in lite pro; do
    number=$((number + 1))
    step "[$number/3] Video with FlashHead $kind, face_$FACE and voice_$VOICE"
    log=$FOLDER/video_$kind.log
    began=$SECONDS
    if (cd "$AVATAR_HOME/FlashHead" && python generate_video.py \
            --ckpt_dir "$AVATAR_HOME/models/flashhead" --wav2vec_dir "$AVATAR_HOME/models/wav2vec2" \
            --model_type "$kind" --cond_image "$FOLDER/face_$FACE.png" --audio_path "$FOLDER/voice_$VOICE.wav" \
            --audio_encode_mode stream --save_file "$FOLDER/video_$kind.mp4") > "$log" 2>&1 &&
            [ -s "$FOLDER/video_$kind.mp4" ]; then
        # The first pieces are slow, because the model is prepared for this GPU. Later pieces show the real speed.
        python - "$log" "$kind" "$((SECONDS - began))" >> "$FOLDER/report.txt" <<'PY'
import re, sys
times = [float(t) for t in re.findall(r"chunk-\d+ done, cost time: ([\d.]+)s", open(sys.argv[1]).read())]
frames = {"lite": 24, "pro": 28}[sys.argv[2]]
steady = sorted(times[3:]) or times
middle = steady[len(steady) // 2]
print(f"{sys.argv[2]:5} {frames / middle:5.1f} frames per second; first piece {times[0]:.0f} s; "
      f"{len(times) * frames / 25:.0f} s of video took {sys.argv[3]} s in total, with loading")
PY
    else
        echo "$kind  FAILED, see video_$kind.log" >> "$FOLDER/report.txt"
        tail -15 "$log"
    fi
done
step "Done."
cat "$FOLDER/report.txt"

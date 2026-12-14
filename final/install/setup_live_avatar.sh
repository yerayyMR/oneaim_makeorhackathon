#!/usr/bin/env bash
# Install SoulX-FlashHead, an avatar that moves its head and may be fast enough for live answers, and two more voices.
# About 35 GB, in the same folder as install/setup_avatar.sh, which must have finished before.
#
# Usage, from any folder (as a cluster job: install/submit_setup_live_avatar.sh):
#   bash <repository>/final/install/setup_live_avatar.sh
#
# Safe to rerun. To remove it again, delete FlashHead, envs/live, models/flashhead, models/wav2vec2,
# models/qwen3-tts-small and models/qwen3-tts-design in that folder.

set -eo pipefail
export AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
ENV=$AVATAR_HOME/envs/live
MODELS=$AVATAR_HOME/models
CODE=$AVATAR_HOME/FlashHead
COMMIT=8ca0f753181ec972eb6eff8455638f0878a74317   # the version that we read and test

[ -f "$AVATAR_HOME/envs/voice/.finished" ] || { echo "ERROR: run install/setup_avatar.sh first" >&2; exit 1; }
export PYTHONNOUSERSITE=1
export CONDA_PKGS_DIRS=$AVATAR_HOME/cache/conda PIP_CACHE_DIR=$AVATAR_HOME/cache/pip
export HF_HOME=$AVATAR_HOME/cache/huggingface TMPDIR=$AVATAR_HOME/cache/tmp HF_HUB_DISABLE_TELEMETRY=1
mkdir -p "$TMPDIR"
CONDA=${CONDA_EXE:-$(command -v conda)} || { echo "ERROR: conda not found" >&2; exit 1; }
step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
echo "host $(hostname), folder $AVATAR_HOME"

step "[1/4] FlashHead code"
[ -d "$CODE/.git" ] || git clone -q https://github.com/Soul-AILab/SoulX-FlashHead.git "$CODE"
git -C "$CODE" checkout -q "$COMMIT"
# mediapipe 0.10.9 is no longer on PyPI. FlashHead only needs it to crop photos, and our faces are already square.
sed -i 's/^import mediapipe as mp$/mp = None  # not installed, see setup_live_avatar.sh/' "$CODE/flash_head/utils/cpu_face_handler.py"

# First, because the explainer video can use it even if the rest of this installation fails.
HF=$AVATAR_HOME/envs/voice/bin/hf
"$HF" download facebook/wav2vec2-base-960h --local-dir "$MODELS/wav2vec2" \
    --include "*.json" "*.txt" "model.safetensors" > /dev/null

step "[2/4] Environment 'live'"
if [ ! -f "$ENV/.finished" ]; then
    rm -rf "${ENV:?}"   # left half-written by an interrupted installation
    "$CONDA" create -q -y -p "$ENV" --override-channels -c conda-forge python=3.10 pip "ffmpeg=7"
    PIP=("$ENV/bin/python" -m pip install -q)
    "${PIP[@]}" torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu128
    # gradio and flask are for FlashHead's own web pages. nccl is for several GPUs, and torch brings its own version.
    grep -vE '^(gradio|flask|nvidia-nccl|mediapipe|xfuser|#)' "$CODE/requirements.txt" > "$TMPDIR/live-requirements.txt"
    "${PIP[@]}" -r "$TMPDIR/live-requirements.txt"
    # Makes it faster. Without it, FlashHead uses the attention of torch.
    "${PIP[@]}" "https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.0.post2/flash_attn-2.8.0.post2%2Bcu12torch2.7cxx11abiTRUE-cp310-cp310-linux_x86_64.whl" ||
        echo "WARNING: flash-attention could not be installed, continuing without it"
    touch "$ENV/.finished"
fi
# xfuser 0.5 and later need a newer torch than FlashHead. Outside the block above, to repair older installations too.
"$ENV/bin/python" -m pip install -q xfuser==0.4.5

step "[3/4] Models"
step "    FlashHead, 14.3 GB"
"$HF" download Soul-AILab/SoulX-FlashHead-1_3B --local-dir "$MODELS/flashhead" > /dev/null
step "    two more voices, 7 GB"
"$HF" download Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice --local-dir "$MODELS/qwen3-tts-small" > /dev/null
"$HF" download Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign --local-dir "$MODELS/qwen3-tts-design" > /dev/null

step "[4/4] Checking the installation"
(cd "$CODE" && "$ENV/bin/python" -c "
import torch
from flash_head.inference import get_pipeline
print('live: torch', torch.__version__)
try:
    import flash_attn; print('flash-attention', flash_attn.__version__)
except ImportError as error:
    print('no flash-attention:', error)")
du -sh "$ENV" "$CODE" "$MODELS"/{flashhead,wav2vec2,qwen3-tts-small,qwen3-tts-design} "$AVATAR_HOME/cache"
step "Done."

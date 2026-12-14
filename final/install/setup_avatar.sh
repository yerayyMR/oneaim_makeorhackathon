#!/usr/bin/env bash
# Install everything for the avatar videos: two conda environments, MuseTalk and the model weights (about 35 GB).
# Everything goes to one folder outside the repository. Nothing is written to ~/.conda, which has little free space.
#
# Usage, from any folder (as a cluster job: install/submit_setup_avatar.sh):
#   bash <repository>/final/install/setup_avatar.sh
#   AVATAR_HOME=/another/folder bash <repository>/final/install/setup_avatar.sh
#
# Safe to rerun: finished steps are skipped or only checked.
# To remove everything again, delete the folder AVATAR_HOME.

set -eo pipefail
export AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
ENVS=$AVATAR_HOME/envs
MODELS=$AVATAR_HOME/models
MUSETALK=$AVATAR_HOME/MuseTalk
mkdir -p "$ENVS" "$MODELS" "$AVATAR_HOME/cache/tmp"

export PYTHONNOUSERSITE=1
export CONDA_PKGS_DIRS=$AVATAR_HOME/cache/conda PIP_CACHE_DIR=$AVATAR_HOME/cache/pip
export HF_HOME=$AVATAR_HOME/cache/huggingface TORCH_HOME=$AVATAR_HOME/cache/torch TMPDIR=$AVATAR_HOME/cache/tmp
export HF_HUB_DISABLE_TELEMETRY=1

step() { echo "[$(date +%H:%M:%S)] ==> $*"; }
new_env() {  # new_env <name> <packages>: create an environment, unless a finished one exists
    [ -f "$ENVS/$1/.finished" ] && return
    rm -rf "${ENVS:?}/$1"   # left half-written by an interrupted installation
    "$CONDA" create -q -y -p "$ENVS/$1" --override-channels -c conda-forge "${@:2}"
}

echo "host $(hostname), folder $AVATAR_HOME"
CONDA=${CONDA_EXE:-$(command -v conda)} || { echo "ERROR: conda not found" >&2; exit 1; }

step "[1/5] Environment 'voice': Qwen3-TTS and the image model for the face"
new_env voice python=3.12 pip sox
"$ENVS/voice/bin/python" -m pip install -q qwen-tts diffusers accelerate soundfile "huggingface_hub[cli]" openpyxl
touch "$ENVS/voice/.finished"

step "[2/5] Environment 'face': MuseTalk, with the old versions it needs"
new_env face python=3.10 pip "ffmpeg<8"
FACE_PIP=("$ENVS/face/bin/python" -m pip install -q)
"${FACE_PIP[@]}" "setuptools<70" wheel "numpy==1.23.5" "cython<3.1"
"${FACE_PIP[@]}" torch==2.0.1 torchvision==0.15.2 torchaudio==2.0.2 --index-url https://download.pytorch.org/whl/cu118

step "[3/5] MuseTalk code and packages"
[ -d "$MUSETALK/.git" ] || git clone -q --depth 1 https://github.com/TMElyralab/MuseTalk.git "$MUSETALK"
git -C "$MUSETALK" log -1 --format='MuseTalk commit %H'
# tensorflow, tensorboard and gradio are for training and for MuseTalk's own web page, which we do not use.
grep -vE '^(tensorflow|tensorboard|gradio)' "$MUSETALK/requirements.txt" > "$AVATAR_HOME/cache/face-requirements.txt"
"${FACE_PIP[@]}" -r "$AVATAR_HOME/cache/face-requirements.txt"
# chumpy (needed by mmpose) does not build in pip's isolated environment.
"${FACE_PIP[@]}" --no-build-isolation chumpy==0.70
"${FACE_PIP[@]}" mmengine
"${FACE_PIP[@]}" mmcv==2.0.1 --only-binary mmcv \
    -f https://download.openmmlab.com/mmcv/dist/cu118/torch2.0.0/index.html
"${FACE_PIP[@]}" --no-build-isolation mmdet==3.1.0 mmpose==1.1.0 "numpy==1.23.5" "opencv-python==4.9.0.80"
touch "$ENVS/face/.finished"

step "[4/5] Model weights"
HF=$ENVS/voice/bin/hf
step "    voice model, 4.5 GB"
"$HF" download Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice --local-dir "$MODELS/qwen3-tts" > /dev/null
step "    image model for the face, 7 GB"
"$HF" download stabilityai/stable-diffusion-xl-base-1.0 --local-dir "$MODELS/sdxl" \
    --include "*.json" "*.txt" "*/*.fp16.safetensors" > /dev/null
step "    MuseTalk and its helper models, 4.5 GB"
W=$MUSETALK/models
mkdir -p "$W/face-parse-bisent"
"$HF" download TMElyralab/MuseTalk --local-dir "$W" \
    --include "musetalkV15/musetalk.json" "musetalkV15/unet.pth" > /dev/null
"$HF" download stabilityai/sd-vae-ft-mse --local-dir "$W/sd-vae" \
    --include "config.json" "diffusion_pytorch_model.bin" > /dev/null
"$HF" download openai/whisper-tiny --local-dir "$W/whisper" \
    --include "config.json" "pytorch_model.bin" "preprocessor_config.json" > /dev/null
"$HF" download yzd-v/DWPose --local-dir "$W/dwpose" --include "dw-ll_ucoco_384.pth" > /dev/null
[ -s "$W/face-parse-bisent/79999_iter.pth" ] ||
    "$ENVS/face/bin/python" -m gdown 154JgKpzCPW82qINcVieuPH3fZ2e0P812 -O "$W/face-parse-bisent/79999_iter.pth"
[ -s "$W/face-parse-bisent/resnet18-5c106cde.pth" ] ||
    curl -fL --no-progress-meter https://download.pytorch.org/models/resnet18-5c106cde.pth \
        -o "$W/face-parse-bisent/resnet18-5c106cde.pth"
# The face detector, which MuseTalk would otherwise download at its first run.
S3FD=$TORCH_HOME/hub/checkpoints/s3fd-619a316812.pth
mkdir -p "$(dirname "$S3FD")"
[ -s "$S3FD" ] ||
    curl -fL --no-progress-meter https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth -o "$S3FD"

step "[5/5] Checking the installation"
"$ENVS/voice/bin/python" -c "
import torch, diffusers, transformers, qwen_tts
print('voice: torch', torch.__version__, 'diffusers', diffusers.__version__, 'transformers', transformers.__version__)"
(cd "$MUSETALK" && "$ENVS/face/bin/python" -c "
import torch, mmcv, mmdet, mmpose, cv2, numpy
from mmcv.ops import nms
from mmpose.apis import inference_topdown, init_model
print('face: torch', torch.__version__, 'mmcv', mmcv.__version__, 'mmpose', mmpose.__version__, 'numpy', numpy.__version__)")
"$ENVS/face/bin/ffmpeg" -version | head -1
du -sh "$ENVS"/* "$MODELS"/* "$MUSETALK" "$AVATAR_HOME/cache" "$AVATAR_HOME"
step "Done."

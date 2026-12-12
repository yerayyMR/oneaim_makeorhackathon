#!/usr/bin/env bash
# Create the conda environment for this project (data preparation and scoring).
#
# Usage, on the login node:  bash scripts/setup_env.sh [env_name]     (default: oneaim1)
#
# Safe to rerun: an existing environment with that name is reused.

# No "-u": conda's activation scripts reference unset variables.
set -eo pipefail

ENV_NAME="${1:-oneaim1}"
PYTHON_VERSION="3.12"   # score.py needs 3.12 or later

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Ignore packages in ~/.local, which could shadow the pinned versions.
export PYTHONNOUSERSITE=1

CONDA_BIN="${CONDA_EXE:-$(command -v conda || true)}"
if [[ -z "$CONDA_BIN" ]]; then
    echo "ERROR: conda not found. Install Miniforge or load your conda module." >&2
    exit 1
fi
source "$("$CONDA_BIN" info --base)/etc/profile.d/conda.sh"

echo "==> [1/3] Conda environment '$ENV_NAME'"
if conda env list | awk -v name="$ENV_NAME" '$1 == name {found=1} END {exit !found}'; then
    echo "Already exists, reusing it."
else
    conda create -y -n "$ENV_NAME" --override-channels -c conda-forge \
        "python=$PYTHON_VERSION" pip
fi
conda env config vars set -n "$ENV_NAME" PYTHONNOUSERSITE=1 >/dev/null
conda activate "$ENV_NAME"
PY="$CONDA_PREFIX/bin/python"

echo "==> [2/3] Python packages"
# requirements.txt is for score.py. The others are what mediqa-oe's data/process_data.py needs; its own
# requirements.txt also lists cloud API packages, which we leave out, and forgets "requests".
"$PY" -m pip install -r "$REPO_ROOT/requirements.txt" nltk requests tqdm "TextGrid==1.5"

echo "==> [3/3] Checking the installation"
"$PY" - <<'EOF'
import sys

import matplotlib
import nltk
import numpy
import requests
import scipy
import textgrid
import tqdm

print("python    ", sys.version.split()[0])
print("numpy     ", numpy.__version__)
print("scipy     ", scipy.__version__)
print("matplotlib", matplotlib.__version__)
print("nltk      ", nltk.__version__)
EOF

echo
echo "Done. Activate with:  conda activate $ENV_NAME"

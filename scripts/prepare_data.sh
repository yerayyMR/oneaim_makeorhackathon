#!/usr/bin/env bash
# Build the conversations with the organisers' script (mediqa-oe) and split them into data/{train,dev,test}.json.
# The three files are already in this repository, so this is only needed to create them again.
#
# Needs the conda environment "oneaim1" (scripts/setup_env.sh), git and internet access. No GPU.
#
# Usage, from any folder:  bash <repository>/scripts/prepare_data.sh
# As a cluster job:        bash <repository>/scripts/submit_prepare_data.sh
#
# Safe to rerun: it downloads the conversations again and overwrites the three files.

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$PROJECT/scripts/split_data.py" ] || {
    echo "ERROR: start this script with bash, not sbatch. For a job use scripts/submit_prepare_data.sh" >&2
    exit 1
}

MEDIQA_URL=https://github.com/jpcorb20/mediqa-oe.git
MEDIQA_COMMIT=34162722f1cd3a67eeb83cab14be260672e2be15   # same commit as SCORER_COMMIT in score.py
MEDIQA=$PROJECT/external/mediqa-oe

find_in_env() {  # find_in_env <environment> <program>: full path of a program in a conda environment
    local base conda_base=""
    if [ -n "${CONDA_EXE:-}" ]; then conda_base=$(dirname "$(dirname "$CONDA_EXE")"); fi
    for base in "$HOME/.conda" "$conda_base" "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/anaconda3"; do
        if [ -x "$base/envs/$1/bin/$2" ]; then echo "$base/envs/$1/bin/$2"; return; fi
    done
    echo "ERROR: $2 not found in conda environment '$1'. Run scripts/setup_env.sh first." >&2
    return 1
}
PY=$(find_in_env oneaim1 python)
export PATH="$(dirname "$PY"):$PATH"   # process_data.py calls plain "python" itself
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
export NLTK_DATA=$PROJECT/external/nltk_data
mkdir -p "$NLTK_DATA"
echo "host $(hostname), python $PY"

echo "==> [1/3] mediqa-oe"
[ -d "$MEDIQA/.git" ] || git clone "$MEDIQA_URL" "$MEDIQA"
git -C "$MEDIQA" checkout --quiet "$MEDIQA_COMMIT"

echo "==> [2/3] Conversations"
cd "$MEDIQA"
# process_data.py takes an interrupted download for a complete one, so always start clean.
rm -rf data/tmp_data
python data/process_data.py
python data/process_data.py --input-file data/test_input_data.json --output-file data/test_transcript.json

echo "==> [3/3] Split and check"
python "$PROJECT/scripts/split_data.py" "$MEDIQA/data" "$PROJECT/data"
echo "Done."

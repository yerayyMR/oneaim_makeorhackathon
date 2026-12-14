#!/usr/bin/env bash
# Needed once: install llama.cpp, the program that runs both language models. It is a Slurm job without a graphics card.
# Usage, from any folder:  bash <repository>/experiments/pipelines_v2/setup.sh
# Output: <AVATAR_HOME>/envs/llamacpp (about 3 GB, on the large drive), experiments/pipelines_v2/results/logs/setup-<job>.out

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"
if [ "${1:-}" != --in-job ]; then
    mkdir -p "$PIPELINES/results/logs"
    exec sbatch --job-name=setup_llamacpp --ntasks=1 --partition=universe,asteroids --exclude=deinosuchus --cpus-per-task=4 --mem=16G --time=01:00:00 \
        --output="$PIPELINES/results/logs/setup-%j.out" --wrap="bash $(printf '%q' "$PIPELINES/setup.sh") --in-job"
fi

ENV=$AVATAR_HOME/envs/llamacpp
CONDA=${CONDA_EXE:-/meta/opt/anaconda3/bin/conda}
# The caches are on the large drive, too, because the home folder has little room.
export CONDA_PKGS_DIRS=$AVATAR_HOME/cache/conda_pkgs CONDA_OVERRIDE_CUDA=12.9
if [ ! -x "$ENV/bin/llama-server" ]; then
    "$CONDA" create --yes --prefix "$ENV" --override-channels --channel conda-forge "llama.cpp=*=cuda129*"
fi
"$ENV/bin/llama-server" --version
ls "$ENV"/lib/libggml-cuda* > /dev/null || { echo "ERROR: this llama.cpp can't use a graphics card" >&2; exit 1; }
source "$SCRIPTS/model.sh"
for file in "$MEDGEMMA" "$(qwen_file)"; do ls -lhL "$file"; done
echo "Done. Next: bash experiments/pipelines_v2/prepare.sh medgemma_all lawrence"

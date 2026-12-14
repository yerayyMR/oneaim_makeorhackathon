#!/usr/bin/env bash
# Translate a German Excel file to English as a Slurm job on a GPU, see scripts/translate_excel.py.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_translation.sh <file.xlsx>               # writes <file>_EN.xlsx next to it
#   bash <repository>/experiments/first_version/scripts/submit_translation.sh <file.xlsx> --limit 30    # quick test, no Excel file
#   MODEL=qwen3:14b GRES=gpu:1,gpumem:20G bash <repository>/experiments/first_version/scripts/submit_translation.sh <file.xlsx>
#
# The default model needs about 40 GB of GPU memory and is downloaded (35 GB) the first time.
# Resumable: after a timeout, submit the same command again. Output: logs/translation-<job>.out

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "${1:-}" ] || { echo "ERROR: give the Excel file as the first argument" >&2; exit 1; }
FILE=$(realpath "$1")
shift

export TASK=translation TASK_SCRIPT=translate_excel.py
export MODEL=${MODEL:-qwen3:32b-q8_0} GRES=${GRES:-gpu:1,gpumem:40G}
export NUM_CTX=${NUM_CTX:-8192}   # enough for one batch of texts; more would not fit on a 46 GB GPU
bash "$SCRIPTS/submit_extraction.sh" "$FILE" "$@"

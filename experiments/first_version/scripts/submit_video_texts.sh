#!/usr/bin/env bash
# Let the model write the texts of the empathetic explainer videos, as a Slurm job on a GPU. Start this with bash.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_video_texts.sh                      # five patients with different situations
#   bash <repository>/experiments/first_version/scripts/submit_video_texts.sh D2N133               # another patient
#   bash <repository>/experiments/first_version/scripts/submit_video_texts.sh D2N133 --overwrite   # write it again
#   bash <repository>/experiments/first_version/scripts/submit_video_texts.sh D2N093 --version ai  # Lawrence: next to the text that was written by hand
#
# The five: D2N205 Angela (serious), D2N075 Betty (anxiety), D2N122 Kyle (only suspected), D2N096 Mrs. Anderson (ruled out)
# and primock57_1_12 Robert (mild). The 13 patients for the final test are always skipped.
#
# Output: web/video_<patient>_empathetic.json, runs/avatar/<patient>/video_text.txt (read this), logs/video_texts-<job>.out
# With --version ai: web/video_<patient>_ai.json and video_text_ai.txt, and VERSION=ai for the video.
# Then, for each patient: FACE=4 VOICE=A VERSION=empathetic bash <repository>/experiments/first_version/scripts/submit_explainer.sh <patient>

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$SCRIPTS/submit_extraction.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
[ $# -gt 0 ] || set -- D2N205 D2N075 D2N122 D2N096 primock57_1_12

export TASK=video_texts TASK_SCRIPT=avatar_video_text.py
export MODEL=${MODEL:-qwen3:14b} TIME=${TIME:-01:00:00}
bash "$SCRIPTS/submit_extraction.sh" --patient "$@"

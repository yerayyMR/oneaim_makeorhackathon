#!/usr/bin/env bash
# Make the tabs of the website from the Excel, once and in advance, as a Slurm job on a GPU. Start this with bash.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_tabs.sh                      # Lawrence, D2N093
#   bash <repository>/experiments/first_version/scripts/submit_tabs.sh D2N096 D2N122        # other patients
#   bash <repository>/experiments/first_version/scripts/submit_tabs.sh D2N093 --overwrite   # make them again, for example after a change in the Excel
#
# The 13 patients for the final test are always skipped.
#
# Output: web/record_<patient>_excel.json, runs/avatar/<patient>/tabs_text.txt (read this), logs/tabs-<job>.out
# The website then shows these tabs, marked as a draft until "checked" is true in the file. TABS=hand at the start of the
# website shows the ones that were written by hand (web/record_<patient>.json).

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$SCRIPTS/submit_extraction.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
[[ $# -gt 0 && $1 != --* ]] || set -- D2N093 "$@"

export TASK=tabs TASK_SCRIPT=avatar_tabs.py
export MODEL=${MODEL:-qwen3:14b} TIME=${TIME:-01:00:00}
bash "$SCRIPTS/submit_extraction.sh" --patient "$@"

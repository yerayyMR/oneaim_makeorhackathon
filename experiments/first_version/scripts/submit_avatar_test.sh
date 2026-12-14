#!/usr/bin/env bash
# Run the avatar's safety test as a Slurm job on a GPU, or ask it single questions. Start this with bash.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/submit_avatar_test.sh                                   # all test questions
#   bash <repository>/experiments/first_version/scripts/submit_avatar_test.sh --ask "Can I stop taking Lasix?"  # your own question
#
#   bash <repository>/experiments/first_version/scripts/submit_avatar_test.sh --language de                     # all of them in German, or es: Spanish
#   bash <repository>/experiments/first_version/scripts/submit_avatar_test.sh --language es --ask "¿Qué es Lasix?"
#
# The model writes the answers itself, as on the website. Other tests: --answers backup or --answers prepared
#
# Outputs: runs/avatar/D2N093/safety_test.txt (test), safety_test_de.txt, safety_test_es.txt,
#          logs/avatar_test-<job>.out (your own questions)

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$SCRIPTS/submit_extraction.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }

export TASK=avatar_test TASK_SCRIPT=avatar_answer.py
export MODEL=${MODEL:-qwen3:14b} TIME=${TIME:-01:00:00}
bash "$SCRIPTS/submit_extraction.sh" "$@"

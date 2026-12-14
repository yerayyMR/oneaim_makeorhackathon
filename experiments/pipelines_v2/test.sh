#!/usr/bin/env bash
# The safety test of one run: does the avatar find emergencies, decline advice, and tell the facts correctly? As a Slurm job.
#
# Usage, from any folder:  bash <repository>/experiments/pipelines_v2/test.sh medgemma_all lawrence          # English, German and Spanish
#                          bash <repository>/experiments/pipelines_v2/test.sh medgemma_all lawrence en       # only English
# Output: safety_test_en.txt, safety_test_de.txt and safety_test_es.txt in the folder of the run
# The questions were written for Lawrence. For other patients, only those are used that fit every patient: emergencies and advice.

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"
use_run "${1:-}" "${2:-}"
LANGUAGES=("${@:3}")
[ ${#LANGUAGES[@]} -gt 0 ] || LANGUAGES=(en de es)
for language in "${LANGUAGES[@]}"; do [[ $language =~ ^(en|de|es)$ ]] || { echo "ERROR: the language must be en, de or es" >&2; exit 1; }; done
if [ -z "${IN_JOB:-}" ]; then
    [ -s "$RESULTS/tabs.json" ] || { echo "ERROR: nothing is prepared yet, run: bash experiments/pipelines_v2/prepare.sh $1 $2" >&2; exit 1; }
    IN_JOB=1 exec sbatch --job-name="v2_test_${WRITER}_$2" --ntasks=1 --partition="${PARTITION:-universe}" --gres=gpu:1,gpumem:24G --cpus-per-task=6 --mem=32G \
        --time=06:00:00 --output="$RESULTS/logs/test-%j.out" --export=ALL --wrap="bash $(printf '%q' "$PIPELINES/test.sh") $1 $2 ${LANGUAGES[*]}"
fi
source "$SCRIPTS/model.sh"
start_model "$WRITER"
for language in "${LANGUAGES[@]}"; do "$PYTHON" "$SCRIPTS/avatar_answer.py" --model "$MODEL_NAME" --language "$language"; done

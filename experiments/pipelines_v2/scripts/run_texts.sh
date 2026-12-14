#!/usr/bin/env bash
# The texts of one run: conversation -> Excel -> checked Excel -> leaflets -> words -> tabs -> answers -> text of the video. Started by prepare.sh.
# Usage: bash run_texts.sh <pipeline> <patient>

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"
use_run "$1" "$2"
source "$SCRIPTS/model.sh"
mkdir -p "$RESULTS/report" "$RESULTS/logs"
step() { echo; echo "[$(date +%H:%M:%S)] ==> $*"; }
run() { "$PYTHON" "$SCRIPTS/$1" "${@:2}"; }
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
BEGAN=$SECONDS VERSION=$(code_version)

start_model medgemma
FIRST="$MODEL_NAME, $(gpu_memory) MiB on the graphics card"
step "[1/7] Excel from the conversation, with $MODEL_NAME"
run make_excel.py "$PIPELINES/conversations/$2.txt" --server "$LLAMA_URL"
if [ "$WRITER" != medgemma ]; then stop_model; start_model "$WRITER"; fi
step "[2/7] Checked Excel: compared with the conversation, with $MODEL_NAME"
run check_excel.py --model "$MODEL_NAME"
step "[3/7] Side effects from the official leaflets"
run avatar_leaflets.py --model "$MODEL_NAME"
step "[4/7] Medical words"
run make_words.py --model "$MODEL_NAME"
step "[5/7] Tabs"
run avatar_tabs.py --model "$MODEL_NAME"
step "[6/7] Questions that this patient can click on, with their answers"
run make_answers.py --model "$MODEL_NAME"
step "[7/7] Text of the video"
run avatar_video_text.py --model "$MODEL_NAME"
cat > "$RESULTS/report/0_run.txt" <<TEXT
REPORT: patient $2, pipeline $1
Made on $(date '+%Y-%m-%d %H:%M'), job ${SLURM_JOB_ID:-none}, on $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)
Excel: $FIRST
Everything else: $MODEL_NAME, $(gpu_memory) MiB on the graphics card
Time: $(((SECONDS - BEGAN) / 60)) minutes. Version of the programs: $VERSION
The only input about the patient is experiments/pipelines_v2/conversations/$2.txt
TEXT
stop_model
run compare_excel.py "$PIPELINES/../../Doctor_Conversations_Train_all_63_EN.xlsx"
echo; cat "$RESULTS/report.txt"

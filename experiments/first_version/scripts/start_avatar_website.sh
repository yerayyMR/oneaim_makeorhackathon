#!/usr/bin/env bash
# Start the avatar's website on a GPU of the cluster. It is a Slurm job that runs in this terminal: squeue --me shows
# it, and it ends with Ctrl+C, when the terminal closes, or after three hours.
#
# Usage, from any folder, after scripts/submit_explainer.sh has made the faces:
#   MODE=record bash <repository>/experiments/first_version/scripts/start_avatar_website.sh     # answers only from the Excel, with the video
#   MODE=advice bash <repository>/experiments/first_version/scripts/start_avatar_website.sh     # answers general health questions
#   ANSWERS=backup MODE=record bash <repository>/experiments/first_version/scripts/start_avatar_website.sh     # prepared answers if the model fails
#   ANSWERS=prepared MODE=record bash <repository>/experiments/first_version/scripts/start_avatar_website.sh   # only the answers that a person wrote
#   TIME=12:00:00 MODE=record bash <repository>/experiments/first_version/scripts/start_avatar_website.sh
#
# The page has tabs if there is web/record_<patient>_excel.json, made from the Excel by scripts/submit_tabs.sh, or
# web/record_<patient>.json, written by hand. TABS=hand prefers the second one. The model writes every answer itself, except the emergency
# messages and when to call for help. The prepared answers of web/answers_D2N093.json are only used with ANSWERS=backup or prepared.
# It prints an address and a password. Forward the whole address, such as atlas:41234, in the Ports tab of VS Code.
# Only the fixed messages and the answers about when to call for help are recorded before the start, and only once
# (runs/avatar/voice_*, clips_*). The model writes all other answers on the spot, and they are also spoken on the spot.
# RECORD=all also records all prepared answers and explained words in all languages, which takes about 50 minutes the first
# time. ANSWERS=prepared always does that. After a change of a text, the next start records only this text.
# The video is only shown if it has the same face and voice, see scripts/submit_explainer.sh. The website shows the version that
# was made from the Excel if there is one (ai), otherwise the empathetic one. VIDEO=empathetic or original chooses another.
# Tabs and video are made in advance with scripts/prepare_patient.sh. Another patient: put D2N096 at the end of the command.
# Other settings: FACE (1-4, default 4), VOICE (A, B, C or none, default A), MODEL (default qwen3:14b),
#   LIVE_FACE (lite, pro or none, default lite), COMPILE=1 (the face starts many minutes later, but moves faster)
# The menu in the top corner changes the page to German or Spanish, see web/page_texts.json and web/translations.json. QUICK=1
# records nothing in these languages.
# The microphone is only on if <AVATAR_HOME>/models/whisper-turbo exists (openai/whisper-large-v3-turbo).

set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PATIENT=${1:-D2N093}
MODE=${MODE:-record}
export AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}
ANSWERS=${ANSWERS:-ai}
[[ $ANSWERS == ai || $ANSWERS == backup || $ANSWERS == prepared ]] || { echo "ERROR: ANSWERS must be ai, backup or prepared" >&2; exit 1; }
[[ $MODE == record || $MODE == advice ]] || { echo "ERROR: MODE must be record or advice" >&2; exit 1; }
command -v srun > /dev/null || { echo "ERROR: srun not found, this needs the cluster" >&2; exit 1; }
[ -f "$AVATAR_HOME/envs/voice/.finished" ] || { echo "ERROR: run final/install/submit_setup_avatar.sh first" >&2; exit 1; }

export TASK_SCRIPT=avatar_website.py TASK_PYTHON=$AVATAR_HOME/envs/voice/bin/python MODEL=${MODEL:-qwen3:14b}
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # everything runs on this machine
srun \
    --job-name="avatar_$MODE" \
    --ntasks=1 \
    --chdir="$PROJECT" \
    --partition="${PARTITION:-universe}" \
    --gres="${GRES:-gpu:1,gpumem:40G}" \
    --cpus-per-task=8 \
    --mem=64G \
    --time="${TIME:-03:00:00}" \
    --pty bash "$PROJECT/scripts/run_extraction.sh" --mode "$MODE" --patient "$PATIENT" \
    --home "$AVATAR_HOME" --face "${FACE:-4}" --voice "${VOICE:-A}" --live-face "${LIVE_FACE:-lite}" --video "${VIDEO:-newest}" --answers "$ANSWERS" --tabs "${TABS:-excel}" ${COMPILE:+--compile-face} ${QUICK:+--quick} $([[ ${RECORD:-} == all ]] && echo --record-all)

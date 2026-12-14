#!/usr/bin/env bash
# Step 1 of 2. Prepare the website for one patient or more: the tabs and the explainer video, both from the Excel.
# The questions are not prepared: the avatar answers them live. Start this with bash; it submits Slurm jobs.
# Step 2 is scripts/start_patient.sh, as often as you like.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/prepare_patient.sh D2N093                # Lawrence
#   bash <repository>/experiments/first_version/scripts/prepare_patient.sh D2N096 D2N122         # several patients
#   bash <repository>/experiments/first_version/scripts/prepare_patient.sh D2N093 --overwrite    # again, for example after a change in the Excel
#   bash <repository>/experiments/first_version/scripts/prepare_patient.sh D2N093 --no-video     # only the tabs and the text of the video
#
# Jobs: tabs (all patients), video_texts (all patients), and then one job "explainer" for each patient, about 30 minutes.
# What already exists is kept, unless --overwrite is given. Only this version "ai" is replaced, never the other videos.
# The 13 patients for the final test are refused.
#
# Read before a patient sees anything: runs/avatar/<patient>/tabs_text.txt and video_text_ai.txt
# Output: web/record_<patient>_excel.json, web/video_<patient>_ai.json, runs/avatar/<patient>/explainer_face4_voiceA_ai/video.mp4
# Then: bash <repository>/experiments/first_version/scripts/start_patient.sh <patient>
# Other settings: FACE (default 4) and VOICE (default A), the same as for the website

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(dirname "$SCRIPTS")"
[ -f "$SCRIPTS/submit_tabs.sh" ] || { echo "ERROR: start this script with bash, not sbatch" >&2; exit 1; }
export FACE=${FACE:-4} VOICE=${VOICE:-A} VERSION=ai

PATIENTS=() AGAIN="" VIDEOS=1
for argument in "$@"; do
    case $argument in
        --overwrite) AGAIN=1 ;;
        --no-video) VIDEOS="" ;;
        -*) echo "ERROR: unknown option $argument" >&2; exit 1 ;;
        *) PATIENTS+=("$argument") ;;
    esac
done
[ ${#PATIENTS[@]} -gt 0 ] || { echo "ERROR: name a patient, such as D2N093" >&2; exit 1; }
python3 - "$PROJECT" "${PATIENTS[@]}" <<'PY' || exit 1
import json, sys
split = json.load(open(f"{sys.argv[1]}/data/excel_split.json", encoding="utf-8"))
known = {patient for fold in split["folds"] for patient in fold} | set(split["never_in_test"])
for patient in sys.argv[2:]:
    if patient in split["test"]:
        sys.exit(f"ERROR: {patient} is reserved for the final test")
    if patient not in known:
        sys.exit(f"ERROR: {patient} is not in the Excel")
PY

number() {  # the number of the job in "Submitted batch job 412345"
    local said
    said=$("$@") || { echo "$said" >&2; return 1; }
    grep -oE '[0-9]+' <<< "$said" | tail -1
}
export TIME=$((1 + ${#PATIENTS[@]} / 3)):00:00
TABS=$(number bash "$SCRIPTS/submit_tabs.sh" "${PATIENTS[@]}" ${AGAIN:+--overwrite})
TEXTS=$(number bash "$SCRIPTS/submit_video_texts.sh" "${PATIENTS[@]}" --version ai ${AGAIN:+--overwrite})
unset TIME
echo "job $TABS: tabs of ${PATIENTS[*]}"
echo "job $TEXTS: video texts of ${PATIENTS[*]}"
for patient in "${PATIENTS[@]}"; do
    video=$PROJECT/runs/avatar/$patient/explainer_face${FACE}_voice${VOICE}_ai/video.mp4
    if [ -z "$VIDEOS" ]; then continue; fi
    if [ -e "$video" ] && [ -z "$AGAIN" ]; then echo "$patient: there is a video already, use --overwrite to make it again"; continue; fi
    job=$(AFTER=$TEXTS OVERWRITE=$AGAIN number bash "$SCRIPTS/submit_explainer.sh" "$patient")
    echo "job $job: video of $patient, starts after job $TEXTS"
done
echo
echo "Watch them: squeue --me        Stop one: scancel <job>"
echo "Then read:  runs/avatar/<patient>/tabs_text.txt and video_text_ai.txt"
echo "And start:  bash scripts/start_patient.sh ${PATIENTS[0]}"

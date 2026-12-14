#!/usr/bin/env bash
# Step 2 of 2. Start the website with the tabs and the video that scripts/prepare_patient.sh has made. Nothing is made again;
# only the answers to questions are written live, in English, German and Spanish.
#
# Usage, from any folder:
#   bash <repository>/experiments/first_version/scripts/start_patient.sh            # Lawrence, D2N093
#   bash <repository>/experiments/first_version/scripts/start_patient.sh D2N096     # another patient
#
# It first says what is prepared. If something is missing, the website starts without it, or with an older version.
# All settings of scripts/start_avatar_website.sh work here, too, such as TIME=12:00:00 or TABS=hand.

set -euo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT="$(dirname "$SCRIPTS")"
PATIENT=${1:-D2N093}
[[ $PATIENT =~ ^[A-Za-z0-9_]+$ ]] || { echo "ERROR: $PATIENT is not the name of a patient" >&2; exit 1; }
cd "$PROJECT"
TABS_FILE=web/record_${PATIENT}_excel.json
VIDEO_FILE=runs/avatar/$PATIENT/explainer_face${FACE:-4}_voice${VOICE:-A}_ai/video.mp4
missing=""

echo "Patient $PATIENT"
if [ -s "$TABS_FILE" ]; then
    echo "  tabs:  from the Excel, made on $(date -r "$TABS_FILE" '+%d.%m.%Y %H:%M')"
    [ ! Doctor_Conversations_Train_all_63_EN.xlsx -nt "$TABS_FILE" ] || echo "         NOTE: the Excel was changed later. To make them again: add --overwrite to prepare_patient.sh"
else
    missing=1
    [ -s "web/record_$PATIENT.json" ] && echo "  tabs:  not made from the Excel yet, so the ones written by hand are shown" || echo "  tabs:  none yet"
fi
if [ -s "$VIDEO_FILE" ]; then
    echo "  video: from the Excel, made on $(date -r "$VIDEO_FILE" '+%d.%m.%Y %H:%M')"
else
    missing=1
    echo "  video: not made from the Excel yet. An older version is shown if there is one"
fi
[ -z "$missing" ] || echo "  To prepare what is missing: bash scripts/prepare_patient.sh $PATIENT"
echo

export MODE=record
exec bash "$SCRIPTS/start_avatar_website.sh" "$PATIENT"

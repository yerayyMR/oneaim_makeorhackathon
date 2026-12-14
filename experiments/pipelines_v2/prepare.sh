#!/usr/bin/env bash
# From only the conversation to the Excel, the tabs, the English video and everything that the website needs.
# Start this with bash; it submits two Slurm jobs for each run: the texts, and then the video.
#
# Usage, from any folder:
#   bash <repository>/experiments/pipelines_v2/prepare.sh medgemma_all lawrence            # one run
#   bash <repository>/experiments/pipelines_v2/prepare.sh both lawrence                    # both pipelines for one patient
#   bash <repository>/experiments/pipelines_v2/prepare.sh both lawrence D2N117 D2N084      # all 6 runs
#   bash <repository>/experiments/pipelines_v2/prepare.sh medgemma_all lawrence --again    # make a run again. The old one is kept in results/old
#   bash <repository>/experiments/pipelines_v2/prepare.sh medgemma_all lawrence --only-texts    # no video, to look at the texts first
#   bash <repository>/experiments/pipelines_v2/prepare.sh medgemma_all lawrence --only-video    # only the video again, for example after a failure
#
# The pipelines:  medgemma_all    the fine-tuned MedGemma does everything
#                 medgemma_qwen   MedGemma makes the Excel, qwen3:14b does the rest
# A new patient:  put the conversation in experiments/pipelines_v2/conversations/<name>.txt
# Output: experiments/pipelines_v2/results/<pipeline>/<patient>/. Read report.txt, tabs_text.txt and video_text.txt before a patient sees anything.

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"
CHOSEN=() PATIENTS=() AGAIN="" ONLY_VIDEO="" ONLY_TEXTS=""
for argument in "$@"; do
    case $argument in
        both) CHOSEN=(medgemma_all medgemma_qwen) ;;
        medgemma_all | medgemma_qwen) CHOSEN+=("$argument") ;;
        --again) AGAIN=1 ;;
        --only-video) ONLY_VIDEO=1 ;;
        --only-texts) ONLY_TEXTS=1 ;;
        -*) echo "ERROR: unknown option $argument" >&2; exit 1 ;;
        *) PATIENTS+=("$argument") ;;
    esac
done
[ ${#CHOSEN[@]} -gt 0 ] && [ ${#PATIENTS[@]} -gt 0 ] || { echo "ERROR: for example: bash experiments/pipelines_v2/prepare.sh both lawrence" >&2; exit 1; }
[ -z "$ONLY_VIDEO" ] || [ -z "$ONLY_TEXTS$AGAIN" ] || { echo "ERROR: --only-video can't be combined with --only-texts or --again" >&2; exit 1; }
command -v sbatch > /dev/null || { echo "ERROR: sbatch not found, this needs the cluster" >&2; exit 1; }
[ -x "$AVATAR_HOME/envs/llamacpp/bin/llama-server" ] || { echo "ERROR: llama.cpp is not installed yet, run: bash experiments/pipelines_v2/setup.sh" >&2; exit 1; }
[ -f "$AVATAR_HOME/envs/voice/.finished" ] && [ -f "$AVATAR_HOME/envs/face/.finished" ] || { echo "ERROR: the voice or the face is not installed" >&2; exit 1; }
for pipeline in "${CHOSEN[@]}"; do for patient in "${PATIENTS[@]}"; do use_run "$pipeline" "$patient"; done; done   # find typing mistakes first

submit() {  # submit <name> <memory of the graphics card> <time> <script> <more options of sbatch>
    sbatch --parsable --job-name="$1" --ntasks=1 --partition="${PARTITION:-universe}" --gres="gpu:1,gpumem:$2" --cpus-per-task=6 --mem=48G --time="$3" \
        --output="$RESULTS/logs/$1-%j.out" "${@:5}" --wrap="bash $(printf '%q' "$SCRIPTS/$4") $pipeline $patient" | cut -d';' -f1
}
echo "version of the programs: $(code_version)"
for pipeline in "${CHOSEN[@]}"; do
    for patient in "${PATIENTS[@]}"; do
        use_run "$pipeline" "$patient"
        if squeue --me --noheader --format=%j 2>/dev/null | grep -qE "^v2_[a-z]+_${WRITER}_$patient\$"; then
            echo "$pipeline $patient: a job for it is still waiting or running, so nothing is started"; continue
        fi
        if [ -n "$ONLY_VIDEO" ]; then
            [ -s "$RESULTS/video_text.json" ] || { echo "$pipeline $patient: there is no text for the video yet"; continue; }
            if [ -d "$RESULTS/video" ]; then mkdir -p "$PIPELINES/results/old"; mv "$RESULTS/video" "$PIPELINES/results/old/$pipeline-$patient-video-$(date +%m%d-%H%M%S)"; fi
            echo "$pipeline $patient: video in job $(submit "v2_video_${WRITER}_$patient" 40G 03:00:00 make_video.sh)"
            continue
        fi
        if [ -n "$(ls -A "$RESULTS" 2>/dev/null)" ]; then
            [ -n "$AGAIN" ] || { echo "$pipeline $patient: there are results already, use --again to make them again"; continue; }
            mkdir -p "$PIPELINES/results/old"
            mv "$RESULTS" "$PIPELINES/results/old/$pipeline-$patient-$(date +%m%d-%H%M%S)"
        fi
        mkdir -p "$RESULTS/logs"   # Slurm cannot write the logs if the folder does not exist
        texts=$(submit "v2_texts_${WRITER}_$patient" 24G 06:00:00 run_texts.sh)
        if [ -n "$ONLY_TEXTS" ]; then echo "$pipeline $patient: texts in job $texts. Afterwards, the video: --only-video"; continue; fi
        video=$(submit "v2_video_${WRITER}_$patient" 40G 03:00:00 make_video.sh --dependency="afterok:$texts" --kill-on-invalid-dep=yes)
        echo "$pipeline $patient: texts in job $texts, then the video in job $video"
    done
done
echo
echo "Watch them:  squeue --me        Stop one: scancel <job>"
echo "Then read:   experiments/pipelines_v2/results/<pipeline>/<patient>/report.txt, tabs_text.txt and video_text.txt"
echo "And start:   bash experiments/pipelines_v2/start.sh ${CHOSEN[0]} ${PATIENTS[0]}"

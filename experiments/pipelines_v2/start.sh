#!/usr/bin/env bash
# Start the website of one run on a graphics card of the cluster: tabs, video and live answers in English, German and Spanish.
# It runs in this terminal and ends with Ctrl+C, when the terminal closes, or after three hours.
#
# Usage, from any folder:  bash <repository>/experiments/pipelines_v2/start.sh medgemma_all lawrence
# It prints an address and a password. Forward the whole address, such as atlas:41234, in the Ports tab of VS Code.
# Other settings: TIME=06:00:00 (longer), LIVE_FACE=none (only a picture and the voice), QUICK=1 (no German and Spanish recordings)

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"
use_run "${1:-}" "${2:-}"
[ -s "$RESULTS/tabs.json" ] || { echo "ERROR: nothing is prepared yet, run: bash experiments/pipelines_v2/prepare.sh $1 $2" >&2; exit 1; }
[ -s "$RESULTS/video/video.mp4" ] || echo "Note: there is no video yet. The website starts without it."
exec srun --job-name="v2_website_${WRITER}_$2" --ntasks=1 --partition="${PARTITION:-universe}" --gres="${GRES:-gpu:1,gpumem:40G}" --cpus-per-task=8 --mem=64G \
    --time="${TIME:-03:00:00}" --pty bash "$SCRIPTS/run_website.sh" "$1" "$2"

#!/usr/bin/env bash
# The model server and the website of one run, on one graphics card. Started by start.sh.

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/common.sh"
use_run "$1" "$2"
source "$SCRIPTS/model.sh"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
start_model "$WRITER"
"$PYTHON" "$SCRIPTS/avatar_website.py" --model "$MODEL_NAME" --home "$AVATAR_HOME" --face "$FACE" --voice "$VOICE" --live-face "${LIVE_FACE:-lite}" ${QUICK:+--quick}

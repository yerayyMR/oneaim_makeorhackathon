# Shared by all shell scripts of this folder: the folders, the checks of the names, and the settings. Use it with: source common.sh

PIPELINES="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS=$PIPELINES/scripts
export AVATAR_HOME=${AVATAR_HOME:-/vol/miltank/users/$USER/oneaim_avatar}   # only the large models and their programs
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1   # voice and face run on this machine
PYTHON=$AVATAR_HOME/envs/voice/bin/python
FACE=4 VOICE=A   # the same in all runs, so that only the language model is different

use_run() {  # use_run <pipeline> <patient>: checks the names and sets RESULTS and WRITER
    case ${1:-} in
        medgemma_all) WRITER=medgemma ;;
        medgemma_qwen) WRITER=qwen ;;
        *) echo "ERROR: the pipeline must be medgemma_all or medgemma_qwen" >&2; return 1 ;;
    esac
    [[ ${2:-} =~ ^[A-Za-z0-9_-]+$ ]] && [ -s "$PIPELINES/conversations/$2.txt" ] || {
        echo "ERROR: no conversation experiments/pipelines_v2/conversations/${2:-<patient>}.txt. There are: $(cd "$PIPELINES/conversations" && ls *.txt | sed 's/\.txt$//' | tr '\n' ' ')" >&2
        return 1
    }
    RESULTS=$PIPELINES/results/$1/$2
    export PIPELINE_RESULTS=$RESULTS
}

code_version() {  # the same letters mean: exactly the same programs and instructions
    (cd "$PIPELINES" && find scripts prompts web -type f ! -name '*.pyc' -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-12)
}

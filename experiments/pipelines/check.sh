#!/usr/bin/env bash
# Optional, about two minutes: do all programs work together? Without a model, a graphics card or a Slurm job, with an invented patient.
# It finds mistakes in the programs before they cost hours. It says nothing about how good the models are.
# It looks up two general words on the internet, such as "asthma", so it also shows whether the websites can be reached from here.
# Usage, from any folder:  bash <repository>/experiments/pipelines/check.sh

set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/common.sh"
FOLDER=$(mktemp -d)
export PIPELINE_RESULTS=$FOLDER/run NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
mkdir -p "$PIPELINE_RESULTS"
PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export LLAMA_URL=http://127.0.0.1:$PORT
python3 "$SCRIPTS/stand_in.py" "$PORT" &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true; rm -rf "$FOLDER"' EXIT
cat > "$FOLDER/conversation.txt" <<'TEXT'
DOCTOR: Hello Alex, how are you?
PATIENT: I have had a cough for two weeks.
DOCTOR: You have a past medical history of asthma.
PATIENT: Yes, and my mouth is dry.
DOCTOR: The chest x-ray was fine. I think it is bronchitis. Take ibuprofen, 200 milligrams, twice a day, for the pain.
PATIENT: Okay.
DOCTOR: We do a blood count next week, and I see you again in two weeks. Measure your temperature daily and call me if you get a fever.
TEXT
sleep 1
step() {
    echo "==> $1"
    "$PYTHON" "$SCRIPTS/$1" "${@:2}" > "$FOLDER/out.txt" 2>&1 || { tail -30 "$FOLDER/out.txt"; echo "ERROR in $1"; exit 1; }
}
step make_excel.py "$FOLDER/conversation.txt" --server "$LLAMA_URL"
for program in avatar_sources avatar_leaflets make_words avatar_tabs make_answers avatar_video_text; do step "$program.py" --model stand-in; done
step compare_excel.py "$PIPELINES/../../Doctor_Conversations_Train_all_63_EN.xlsx"
for language in en de es; do step avatar_answer.py --model stand-in --language "$language"; done
"$PYTHON" - "$PIPELINE_RESULTS" "$SCRIPTS" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from avatar_sources import changes_medicine, safe_instruction
run = Path(sys.argv[1])
read = lambda name: json.loads((run / name).read_text(encoding="utf-8"))
words, answers, slides = read("words.json")["words"], read("answers.json")["answers"], read("video_text.json")["slides"]
said = " ".join(slide["say"] for slide in slides)
heard = said + json.dumps(read("tabs.json")) + json.dumps(answers)
# An instruction of a warning sign, and what the patient may hear. None: nothing is changed.
rule = {
    "increase Lasix dose or hospital admission if no improvement": "Call the doctor right away",
    "Double the tablets": "Call the doctor",
    "Stop the medication and call the doctor": "Call the doctor",
    "Stop taking lasix and call 112": "Call 112",
    "Skip the next dose, call the doctor or 112, go to the emergency department": "Call the doctor or call 112 or go to the emergency department",
    "Take an extra 40 mg and call emergency services": "Call 112",
    "Call the doctor": None,
    "Call the doctor or 112, go to the emergency department": None,
    "Stop the exercise and call the doctor": None,
    "Make an earlier appointment": None,
}
wrong = [text for text, new in rule.items() if (safe_instruction(text) if changes_medicine(text, {"lasix"}) else None) != new]
if wrong:
    print("The safety rule does not work for:", *wrong, sep="\n  ")
checks = {
    "safety rule: all examples": not wrong,
    "safety rule: nobody tells the patient to change a medicine": "increase ibuprofen" not in heard.lower() and "double the ibuprofen" not in heard.lower(),
    "safety rule: the patient hears to call the doctor": "call your doctor right away if you notice this: more pain" in said,
    "safety rule: it is in the report": "SAFETY, Warning Signs 2" in (run / "report.txt").read_text(encoding="utf-8"),
    "words have a source": bool(words) and all(word["source"]["url"].startswith("https://") for word in words),
    "there are questions to click on": "Why do I take ibuprofen?" in answers or len(answers) >= 2,
    "the invented key message is left out": "99 tab" not in said + json.dumps(read("tabs.json")),
    "no side effects in the video": "side effect" not in said.lower(),
    "side effects have a link": any(card.get("links") for tab in read("tabs.json")["tabs"] if tab["id"] == "medicines" for card in tab["cards"]),
    "the old illness is marked": "(pre-existing)" in (run / "report.txt").read_text(encoding="utf-8"),
}
for name, good in checks.items():
    print("ok     " if good else "PROBLEM", name)
sys.exit(0 if all(checks.values()) else "Something does not work yet. Please show this to Claude.")
PY
echo "All programs work together."

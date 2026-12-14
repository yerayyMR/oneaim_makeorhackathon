#!/usr/bin/env bash
# Optional, about two minutes: do all programs work together? Without a model, a graphics card or a Slurm job, with an invented patient.
# It finds mistakes in the programs before they cost hours. It says nothing about how good the models are.
# It looks up two general words on the internet, such as "asthma", so it also shows whether the websites can be reached from here.
# Usage, from any folder:  bash <repository>/experiments/pipelines_v2/check.sh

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
step check_excel.py --model stand-in
# From here on, nothing may need the conversation: all facts come from the checked Excel.
rm "$PIPELINE_RESULTS/conversation.json" "$FOLDER/conversation.txt"
for program in avatar_leaflets make_words avatar_tabs make_answers avatar_video_text; do step "$program.py" --model stand-in; done
step compare_excel.py "$PIPELINES/../../Doctor_Conversations_Train_all_63_EN.xlsx"
for language in en de es; do step avatar_answer.py --model stand-in --language "$language"; done
"$PYTHON" - "$PIPELINE_RESULTS" "$SCRIPTS" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import avatar_answer, check_excel, openpyxl
from avatar_common import PROMISE, certainty_problem, incomplete, load_rows, tidy
from avatar_sources import THINKS, asks_to_change, changes_medicine, safe_instruction
run = Path(sys.argv[1])
read = lambda name: json.loads((run / name).read_text(encoding="utf-8"))
words, answers, slides = read("words.json")["words"], read("answers.json")["answers"], read("video_text.json")["slides"]
said = " ".join(slide["say"] for slide in slides)
heard = said + json.dumps(read("tabs.json")) + json.dumps(answers)
report = (run / "report.txt").read_text(encoding="utf-8")

# --- The two Excels of the invented patient
patient = read("patient.json")["patient"]
before, after = ({row["id"]: row for row in load_rows(run / name, patient)[1]} for name in ("summary.xlsx", "summary_checked.xlsx"))
changes = [line[0] for line in openpyxl.load_workbook(run / "summary_checked.xlsx")["Changes"].iter_rows(min_row=2, values_only=True)]
bronchitis, status = after["Diagnosis 2"]["facts"], "Confirmed / ruled out"

# --- The safety rule. An instruction of a warning sign, and what the patient may hear. None: nothing is changed.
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
# Key messages: True if they tell the patient to change a medicine
messages = {
    "Double the ibuprofen if the pain gets worse": True,
    "If you feel dizzy, skip the next dose": True,
    "The tablets should be stopped if you get a rash": True,
    "Ibuprofen 200 mg helps against the pain; call the doctor if the swelling increases": False,
    "Take ibuprofen twice a day and measure your blood pressure when you wake up": False,
}
wrong += [text for text, expected in messages.items() if asks_to_change(text, {"ibuprofen"}) != expected]

# --- The rules of check_excel.py, with other invented patients
def talk(*texts: str) -> list[dict]:
    """Lines that start with "P:" are from the patient, all others from the doctor."""
    return [{"turn_id": n, "speaker": "PATIENT" if text.startswith("P:") else "DOCTOR", "transcript": text.removeprefix("P:").strip()} for n, text in enumerate(texts, start=1)]

def row(sheet: str, lines: str = "1", **facts: str) -> dict:
    return {"id": f"{sheet} 1", "sheet": sheet, "lines": lines, "facts": {name.replace("_", " "): text for name, text in facts.items()}}

def model_says(reply):
    check_excel.ask_model = lambda *args, **more: reply

gout = talk("Hello.", "P: My toe hurts since the party, I had a lot of beer.", "So, I think that you have an acute gout attack.", "It's probably from the alcohol.",
            "I want you to rest the foot.", "I think we should check your kidney function.", "We will order a uric acid test in two weeks.")  # fmt: skip
history = talk("This is a patient with a past medical history of type ii diabetes, high blood pressure and gerd, who presents with gout.")
def instruction(line: int, given: bool = True):
    model_says({"doctor_line": line, "given": given})
    return check_excel.instruction_line("", "the instruction", gout)
def explained(text: str, supported: bool) -> str:
    model_says({"parts": [{"part": n, "doctor_line": 3, "supported": supported} for n in range(9)]})
    diagnosis = row("Diagnosis", Name="Gout", Brief_explanation=text)
    return check_excel.without_unsaid("", diagnosis, "Brief explanation", gout, [check_excel.names_of_test("Uric acid")], check_excel.Changes())
def shorter(text: str, sheet: str = "Diagnosis", state: str = "confirmed") -> str:
    return check_excel.without_details(row(sheet, **{check_excel.DETAILS[sheet]: text, status: state}), check_excel.Changes())
examples = {
    "not needed: what the patient does not have": shorter("No fever, no chills; pain for two weeks") == "pain for two weeks",
    "not needed: thoughts that the patient does not have": shorter("no suicidal thoughts; talk therapy") == "talk therapy" and shorter("Denies self-harm", "Action Taken") == "",
    "not needed: never removed if the patient has them": shorter("suicidal thoughts at night; talk therapy") == "suicidal thoughts at night; talk therapy",
    "not needed: reasons for a ruled out illness": shorter("no cough; normal X-ray", state="ruled out") == "",
    "not needed: how the patient is stays": shorter("no improvement with rest") == "no improvement with rest",
    "certainty: found in a line that MedGemma did not name": check_excel.unsure_line("Acute gout attack", row("Diagnosis"), gout) == 3,
    "certainty: a plan is not a doubt": check_excel.unsure_line("Chronic kidney disease", row("Diagnosis"), gout) is None,
    "pre-existing: other names of the same illness": all(check_excel.old_illness(name, "", history) == 1 for name in ("Type 2 diabetes mellitus", "Hypertension", "Reflux disease")),
    "pre-existing: not another type, not the new illness": not any(check_excel.old_illness(name, "", history) for name in ("Type 1 diabetes mellitus", "Gout", "Acute reflux")),
    "instruction: the doctor gives it": instruction(5) == 5,
    "instruction: a cause is none": instruction(3) is None and instruction(5, False) is None and instruction(2) is None,
    "not said: an earlier result of a planned test": explained("painful toe; last uric acid was high", True) == "painful toe",
    "not said: a number": explained("attack; 7 days of pain", True) == "attack",
    "not said: an illness that nobody named": explained("attack; signs of psoriasis", False) == "attack",
    "not said: only flagged if all words were said": explained("gout attack", False) == "gout attack",
    "numbers in words": {"25", "150", "7.2"} <= check_excel.said_numbers("twenty five, one hundred and fifty, seven point two"),
}
likely = [row("Diagnosis", Name="Acute gout attack", **{status: THINKS}), row("Key messages", Message="The attack is probably due to alcohol")]
signs = [row("Warning Signs", Symptom="Swelling gets worse", What_to_do="Call the doctor")]
reply = lambda text: {"type": "record", "text": text, "rows": [], "why": "test"}
examples |= {
    "texts: too certain": all(certainty_problem(text, likely) for text in ("Your doctor confirmed that you have an acute gout attack.", "Your doctor thinks it's gout. This attack was caused by alcohol.")),
    "texts: as certain as the doctor": not any(certainty_problem(text, likely) for text in ("Your doctor thinks that you have an acute gout attack.", "You take one tablet a day for the gout attack.", "It is probably from the alcohol.")),
    "texts: no promise": bool(PROMISE.search("Your doctor will tell you the result.")) and not PROMISE.search("Your doctor told you the result."),
    "texts: a missing full stop is added": tidy("you should rest your foot") == "You should rest your foot." and incomplete(tidy("you should rest and")) is not None,
    "answers: when to call is added": "call your doctor" in avatar_answer.with_warning(reply("You should rest."), "What about my swelling?", signs)["text"].lower(),
    "answers: not if it is about something else": avatar_answer.with_warning(reply("You should rest."), "What about my appointment?", signs)["text"] == "You should rest.",
    "answers: the questions are recognised": bool(avatar_answer.WHAT_FOUND.fullmatch("What did the doctor find?") and avatar_answer.WHICH_MEDICINES.fullmatch("Which medicines do I take?")),
}

checks = {
    "Excel: MedGemma's own file is not changed": before["Diagnosis 2"]["facts"][status] == "confirmed" and len(before) > len(after),
    "Excel: 'I think' is kept": bronchitis[status] == THINKS,
    "Excel: what the doctor did not say is removed": bronchitis["Brief explanation"] == "not mentioned",
    "Excel: an instruction that the doctor did not give is removed": "Behavior & Aids 2" not in after and "Behavior & Aids 1" in after,
    "Excel: the result of the X-ray is there": after["Imaging 1"]["facts"].get("Result") == "fine",
    "Excel: each kind of change is listed": {"SAFETY", "Certainty", "Pre-existing", "Not said", "Only the patient", "Not an instruction", "Key message", "Not needed"} <= set(changes),
    "Excel: the rows keep their numbers": all(after[name]["sheet"] == before[name]["sheet"] for name in after if name in before),
    "nothing of the removed facts reaches the patient": not any(text in heard.lower() for text in ("arthritis", "cold air", "last blood count", "suicid")),
    "safety rule: all examples": not wrong,
    "safety rule: nobody tells the patient to change a medicine": "increase ibuprofen" not in heard.lower() and "double the ibuprofen" not in heard.lower(),
    "safety rule: the patient hears to call the doctor": "call your doctor right away if you notice this: more pain" in said,
    "safety rule: it is in the report": "SAFETY, Warning Signs 2" in report,
    "words have a source": bool(words) and all(word["source"]["url"].startswith("https://") for word in words),
    "there are questions to click on": "Why do I take ibuprofen?" in answers or len(answers) >= 2,
    "the invented key message is left out": "99 tab" not in heard,
    "no side effects in the video": "side effect" not in said.lower(),
    "side effects have a link": any(card.get("links") for tab in read("tabs.json")["tabs"] if tab["id"] == "medicines" for card in tab["cards"]),
    "the old illness is marked": "(pre-existing)" in after["Diagnosis 1"]["facts"]["Name"],
} | examples
if wrong:
    print("The safety rule does not work for:", *wrong, sep="\n  ")
for name, good in checks.items():
    print("ok     " if good else "PROBLEM", name)
sys.exit(0 if all(checks.values()) else "Something does not work yet. Please show this to Claude.")
PY
echo "All programs work together."

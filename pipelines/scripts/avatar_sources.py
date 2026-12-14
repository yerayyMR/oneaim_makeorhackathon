"""Keep the diagnoses, causes and reasons that the doctor said to the patient, and how sure the doctor was.

The Excel sometimes also contains what only the patient said. Example: the patient tells that they ate salty food. The
doctor only speaks of their diet. So the avatar must not say that the doctor found a problem with salty food.

    Dictation       What the doctor dictates after the patient has left does not count. A row that is only based on it is
                    left out, because a video must not be the first to tell the patient.
    Sources         A fact stays if the doctor used its words, not only in a question. Only for words that the patient
                    said, but not the doctor, the model looks for the line in which the doctor confirms them.
                    Without such a line, this part is left out, or the whole row if it is the name of the diagnosis.
    Certainty       "I think" shortly before the diagnosis changes "confirmed" to "the doctor thinks so".
    Tests           Each one is marked as planned or as already done.
    Key messages    A key message only stays if it names a line of the doctor, if its numbers were said, and if its words did not
                    only come from the patient.
    Safety          A warning sign must never tell the patient to change a medicine on their own, such as "increase the dose". Then only
                    the part about getting help stays, see safe_instruction(). Other rows like this are named in the report.
    Not discussed   A symptom that could be urgent gets the fixed advice to contact the practice, or 112 if it is severe
                    or gets worse. Only if the doctor says nothing with the same words after the patient told it.

Nothing disappears silently: everything that is left out is returned as a list, for a person to check. The Excel file is
never changed. prepare.sh does this once for each run and saves the result in visit.json; all later programs read that file.
"""

import argparse
import json
import re
from pathlib import Path

from avatar_common import EMERGENCY_WORDS, EXCEL, PROMPTS, RESULTS, ask_model, json_object, load_rows, note, numbers, patient_id
from avatar_language import medicine_names

# A change of a medicine: one word of each list, or the name of one of the patient's medicines instead of the second one
CHANGE = re.compile(
    r"\b(increas\w*|rais(e|es|ed|ing)|doubl(e|es|ed|ing)|reduc\w+|decreas\w*|lower\w*|stop\w*|skip\w*|paus(e|es|ed|ing)|hold(ing)?|adjust\w*|chang(e|es|ed|ing)|"
    r"switch\w*|start\w*|restart\w*|resum(e|es|ed|ing)|discontinu\w*|(up)?-?titrat\w*|escalat\w*|add(ing)?|extra|additional|higher|"
    r"take (more|less|another|a second|two))\b",
    re.IGNORECASE,
)
MEDICINE = re.compile(
    r"\b(dos(e|es|age|ages|ing)|medicines?|medications?|meds|tablets?|pills?|capsules?|insulin|diuretics?|antibiotics?|steroids?|painkillers?|milligrams?|"
    r"units?|puffs?|inhalers?)\b|\d ?(mg|mcg|ml)\b",
    re.IGNORECASE,
)
CONDITION = re.compile(r"\b(if|when|whenever|unless|in case)\b", re.IGNORECASE)
# Facts that say which illness it is, or why
COLUMNS = {
    "Diagnosis": ["Name", "Brief explanation"],
    "Medication": ["What for", "Side effects"],
    "Lab": ["Why"],
    "Imaging": ["Why"],
}
STATUS = "Confirmed / ruled out"
THINKS = "the doctor thinks so"
UNSURE = re.compile(r"\b(i think|i do think|my guess|i believe|probably|likely|looks like|seems|suspect)\b", re.IGNORECASE)
ASKS = re.compile(r"\b(do|did|have|are|were|had|can) you\b|\bany (history|family|previous|pain|other)\b|\bis (that|it|the)\b.*\?", re.IGNORECASE)
DICTATION = re.compile(r"\b(she|her|he|his|him|the patient|patient's|assessment|summarize|dragon)\b|-old\b", re.IGNORECASE)
HARMLESS = set("""
    about after again also another approx around because been before being bring came come confirmed could daily days diagnosed does
    doing done each even evening ever every existing feel feeling felt from getting going good have here into just keep know known
    last left less like little lots made make many maybe mentioned mild months more morning most much need needed never notice
    noticed only other over past probably really related right same seems severe should side since some sometimes started still such
    take taken than that them then there these they thing things think this those time today usually very want week weekend weeks
    well went were what when where which while will with without would year years your
""".split())
USUAL = {"once", "twice", "daily", "tablet", "tablets", "milligram", "milligrams", "doctor", "call", "please"}  # in key messages
AROUND = 2  # lines before and after


def stems(text: str) -> set[str]:
    """The first five letters of the important words, so that "breath" and "breathing" are the same."""
    return {word[:5] for word in re.findall(r"[a-z]{4,}", text.lower()) if word not in HARMLESS}


def load_lines(person: dict) -> list[dict]:
    """The conversation of this run, as lines with turn_id, speaker and transcript."""
    return json.loads((RESULTS / "conversation.json").read_text(encoding="utf-8"))["lines"]


def with_patient(lines: list[dict]) -> list[dict]:
    """The lines until the patient has left. Afterwards, some doctors dictate their notes."""
    last = max((line["turn_id"] for line in lines if line["speaker"] != "DOCTOR"), default=0)
    start = next((n for n, line in enumerate(lines) if line["turn_id"] > last and DICTATION.search(line["transcript"])), len(lines))
    return lines[:start]


def is_question(text: str) -> bool:
    return len(text.split()) <= 40 and bool(ASKS.search(text) or text.rstrip().endswith("?") and len(text.split()) > 2)


def pieces(fact: str, is_name: bool) -> list[str]:
    """The parts of a fact, with the commas and brackets between them. A name is only cut at its brackets."""
    return re.findall(r"\([^()]*\)|[^()]+" if is_name else r"\([^()]*\)|[^,;()]+|[,;()]", fact)


def join(parts: list[str], wrong: set[int]) -> str:
    """The fact without its wrong parts. A bracket belongs to the words before it, so it goes with them."""
    kept, removed = [], False
    for n, part in enumerate(parts):
        removed = n in wrong or (removed and part[0] == "(")
        if not removed:
            kept.append(part)
    text = re.sub(r"\s+", " ", "".join(kept))
    text = re.sub(r"\s*([,;])(?:\s*[,;])+", r"\1", text)
    return re.sub(r"\s+([,;])", r"\1", text).strip(" ,;")


def cited_lines(row: dict) -> set[int]:
    numbers = set()
    for first, last in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", row["lines"]):
        numbers |= set(range(int(first), int(last or first) + 1))
    return numbers


def not_confirmed(model: str, fact: str, words: list[str], row: dict, lines: list[dict]) -> list[str]:
    """The words that only the patient said."""
    wanted = {word[:5] for word in words}
    near = cited_lines(row) | {line["turn_id"] for line in lines if wanted & stems(line["transcript"])}
    shown = [line for line in lines if any(abs(line["turn_id"] - n) <= AROUND for n in near)]
    reply = ask_model(
        model,
        (PROMPTS / "avatar_sources.txt").read_text(encoding="utf-8").strip(),
        f"Fact: {json.dumps(fact, ensure_ascii=False)}\nWords: {', '.join(words)}\n\nConversation:\n"
        + "\n".join(f"{line['turn_id']} {line['speaker']}: {line['transcript']}" for line in shown),
        json_object(
            words={
                "type": "array",
                "items": json_object(
                    word={"type": "string", "enum": words}, doctor_line={"type": "integer"}, confirmed={"type": "boolean"}
                ),
            }
        ),
    )
    said = {line["turn_id"] for line in shown if line["speaker"] == "DOCTOR" and not is_question(line["transcript"])}
    confirmed = {w["word"] for w in (reply or {"words": []})["words"] if w["confirmed"] and w["doctor_line"] in said}
    return [word for word in words if word not in confirmed]


def is_unsure(name: str, row: dict, lines: list[dict]) -> bool:
    """Does the doctor say "I think" or similar at most ten words before this diagnosis?"""
    wanted = stems(re.sub(r"\([^()]*\)", "", name))
    said = " ".join(line["transcript"] for line in lines if line["speaker"] == "DOCTOR" and line["turn_id"] in cited_lines(row))
    return any(wanted & stems(" ".join(said[match.end() :].split()[:10])) for match in UNSURE.finditer(said))


def check_row(model: str, row: dict, lines: list[dict], review: list[str]) -> dict | None:
    """The row with only what the doctor said, or None. What is left out goes to review."""
    facts = dict(row["facts"])
    cited = cited_lines(row)
    if cited and lines and min(cited) > lines[-1]["turn_id"]:
        review.append(f"{row['id']}: {facts}. The doctor only dictated this after the patient had left (line {row['lines']}), so it is left out.")
        return None
    doctor = stems(" ".join(line["transcript"] for line in lines if line["speaker"] == "DOCTOR" and not is_question(line["transcript"])))
    patient = stems(" ".join(line["transcript"] for line in lines if line["speaker"] != "DOCTOR"))
    for column in COLUMNS.get(row["sheet"], []):
        fact = facts.get(column, "")
        words = [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", fact.lower())) if w[:5] in (patient - doctor) and w not in HARMLESS]
        if not words or not (wrong := not_confirmed(model, fact, words, row, lines)):
            continue
        parts = pieces(fact, column == "Name")
        places = {n for n, part in enumerate(parts) if any(re.search(rf"\b{re.escape(word)}\b", part, re.IGNORECASE) for word in wrong)}
        shorter = join(parts, places)
        review.append(f"{row['id']}, {column}: \"{fact}\" -> \"{shorter or 'left out'}\". Only the patient said: {', '.join(wrong)} (line {row['lines']}).")
        if column == "Name" and not shorter:
            return None
        facts[column] = shorter
    if facts.get(STATUS, "").startswith("confirmed") and "(pre-existing" not in facts["Name"] and is_unsure(facts["Name"], row, lines):
        facts[STATUS] = THINKS
    return row | {"facts": {name: value for name, value in facts.items() if value}}


def key_message(model: str, row: dict, lines: list[dict], review: list[str]) -> dict | None:
    """A key message of the Excel if it comes from the doctor, or None."""
    message, cited = row["facts"].get("Message", ""), cited_lines(row)
    doctor = [line for line in lines if line["speaker"] == "DOCTOR" and not is_question(line["transcript"])]
    problem = ""
    if not any(line["turn_id"] in cited for line in doctor):
        problem = "it names no line in which the doctor says this"
    elif new := numbers(message) - numbers(" ".join(line["transcript"] for line in lines)) - {"112"}:
        problem = f"nobody said this number: {', '.join(sorted(new))}"
    else:
        said = stems(" ".join(line["transcript"] for line in doctor))
        patient = stems(" ".join(line["transcript"] for line in lines if line["speaker"] != "DOCTOR"))
        words = [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", message.lower())) if w[:5] in (patient - said) and w not in HARMLESS | USUAL]
        if words and (wrong := not_confirmed(model, message, words, row, lines)):
            problem = f"only the patient said: {', '.join(wrong)}"
    if problem:
        review.append(f"{row['id']}: \"{message}\" is left out, because {problem} (line {row['lines'] or 'none'}).")
        return None
    return row


def changes_medicine(text: str, medicines: set[str]) -> bool:
    """Does a text speak of changing a medicine? medicines: the names of the patient's medicines, in small letters."""
    named = any(re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE) for name in medicines)
    return bool(CHANGE.search(text)) and (named or bool(MEDICINE.search(text)))


def safe_instruction(text: str) -> str:
    """Only the part of an instruction that is about getting help. It is never less urgent than before.

    "Increase the dose or hospital admission" becomes "Call the doctor right away": whether somebody has to stay in a hospital is a
    decision of the doctor, but it shows that it is urgent. "Stop the tablets and call 112" becomes "Call 112".
    """
    urgent = bool(EMERGENCY_WORDS.search(text))
    parts = []
    if not urgent or re.search(r"\b(doctor|physician|practice|office|clinic|contact|call (me|us)|let (me|us) know|appointment)\b", text, re.IGNORECASE):
        soon = not urgent and re.search(r"\bhospital\w*|\badmission\b|\bright away\b|\bimmediately\b|\burgent\w*", text, re.IGNORECASE)
        parts.append("call the doctor right away" if soon else "call the doctor")
    if re.search(r"\b112\b|one one two|ambulance|emergency (services?|number|line|call)", text, re.IGNORECASE):
        parts.append("call 112")
    if re.search(r"\bemergency\b(?! (services?|number|line|call))", text, re.IGNORECASE):
        parts.append("go to the emergency department")
    joined = " or ".join(parts)
    return joined[:1].upper() + joined[1:]


def without_own_changes(rows: list[dict], review: list[str]) -> list[dict]:
    """The rows, so that no warning sign or key message makes the patient change a medicine on their own."""
    medicines, result = medicine_names(rows), []
    for row in rows:
        facts = row["facts"]
        if row["sheet"] == "Warning Signs" and changes_medicine(facts.get("What to do", ""), medicines):
            new = safe_instruction(facts["What to do"])
            review.append(f"SAFETY, {row['id']}: \"{facts['What to do']}\" sounds as if the patient should change a medicine alone. The patient hears: "
                          f"\"{new}\" (line {row['lines'] or 'none'}). Please check what the doctor said.")  # fmt: skip
            row = row | {"facts": facts | {"What to do": new}}
        elif row["sheet"] in ("Key messages", "Behavior & Aids", "Follow-up", "Unexplained Symptoms"):
            text = "; ".join(facts.values())
            if CONDITION.search(text) and changes_medicine(text, medicines):
                left_out = row["sheet"] == "Key messages"
                review.append(f"SAFETY, {row['id']}: \"{text}\" may sound as if the patient should change a medicine alone. "
                              f"{'It is left out' if left_out else 'It is NOT changed, so please read it'} (line {row['lines'] or 'none'}).")  # fmt: skip
                if left_out:
                    continue
        result.append(row)
    return result


def not_discussed(model: str, lines: list[dict], review: list[str]) -> list[dict]:
    """Symptoms that could be urgent and that the doctor did not address. They are not interpreted."""
    reply = ask_model(
        model,
        (PROMPTS / "avatar_not_discussed.txt").read_text(encoding="utf-8").strip(),
        "\n".join(f"{line['turn_id']} {line['speaker']}: {line['transcript']}" for line in lines),
        json_object(
            symptoms={"type": "array", "items": json_object(patient_line={"type": "integer"}, symptom={"type": "string"})}
        ),
    )
    patient = {line["turn_id"]: line["transcript"] for line in lines if line["speaker"] != "DOCTOR"}
    rows = []
    for found in (reply or {"symptoms": []})["symptoms"]:
        number, symptom = found["patient_line"], found["symptom"].strip(" .")
        if number not in patient or not 1 <= len(symptom.split()) <= 12:
            continue
        # Better no remark than a wrong one: one common word in a later line of the doctor is enough.
        later = stems(" ".join(line["transcript"] for line in lines if line["speaker"] == "DOCTOR" and line["turn_id"] > number))
        if stems(symptom) & later or not stems(symptom):
            review.append(f"Could be urgent: \"{symptom}\" (line {number}). The doctor seems to talk about it later, so nothing is said.")
            continue
        review.append(f"Could be urgent: \"{symptom}\" (line {number}). The patient is told that the doctor didn't talk about it.")
        rows.append({
            "id": f"Not discussed {len(rows) + 1}",
            "sheet": "Not discussed",
            "lines": str(number),
            "facts": {
                "Symptom that the patient told": symptom,
                "The doctor": "did not talk about it",
                "What to do": "contact the practice soon, and call 112 if it is severe or gets worse",
            },
        })  # fmt: skip
    return rows[:2]


def doctor_only(model: str, person: dict, rows: list[dict]) -> tuple[list[dict], list[str]]:
    """The rows that may be used, and what a person should check."""
    lines, review = with_patient(load_lines(person)), []
    rows = without_own_changes([row | {"first": False} for row in rows], review)
    checked = [(key_message if row["sheet"] == "Key messages" else check_row)(model, row, lines, review) for row in rows]
    result = [row for row in checked if row]
    for row in result:
        if row["sheet"] in ("Lab", "Imaging"):
            row["facts"]["Status"] = "already done" if re.search(r"already done|done today", row["facts"].get("What", "")) else "planned, not done yet"
    return result + not_discussed(model, lines, review), review


def load_visit(model: str, excel: Path, patient: str) -> tuple[dict, list[dict], list[str]]:
    """Like load_rows, but with the checks above, and a list of what a person should check.

    The checks are made once for each run. So the tabs, the video and the answers all use exactly the same facts.
    """
    saved = RESULTS / "visit.json"
    if saved.exists():
        visit = json.loads(saved.read_text(encoding="utf-8"))
        return visit["person"], visit["rows"], visit["review"]
    person, rows = load_rows(excel, patient)
    rows, review = doctor_only(model, person, rows)
    for line in review:
        print(f"[to check] {line}", flush=True)
    new = saved.with_suffix(".new")
    new.write_text(json.dumps({"person": person, "rows": rows, "review": review}, indent=1, ensure_ascii=False), encoding="utf-8")
    new.replace(saved)
    return person, rows, review


def main() -> None:
    parser = argparse.ArgumentParser(description="Check who said what, and show what is left out.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    (RESULTS / "visit.json").unlink(missing_ok=True)
    _, rows, review = load_visit(args.model, EXCEL, patient_id())
    note("2_who_said_it", ["=== 2. What was left out or is doubtful: please compare with the conversation"] + ([f"- {line}" for line in review] or ["nothing"]))
    print(f"{len(rows)} rows are used, {len(review)} remarks")


if __name__ == "__main__":
    main()

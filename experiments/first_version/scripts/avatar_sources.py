"""Keep the diagnoses, causes and reasons that the doctor said to the patient, and how sure the doctor was.

The Excel sometimes also contains what only the patient said. Example: the patient tells that they ate salty food. The
doctor only speaks of their diet. So the avatar must not say that the doctor found a problem with salty food.

    Corrections     web/corrections.json comes first: what a person corrected is used as it is.
    Dictation       What the doctor dictates after the patient has left does not count. A row that is only based on it is
                    left out, because a video must not be the first to tell the patient.
    Sources         A fact stays if the doctor used its words, not only in a question. Only for words that the patient
                    said, but not the doctor, the model looks for the line in which the doctor confirms them.
                    Without such a line, this part is left out, or the whole row if it is the name of the diagnosis.
    Certainty       "I think" shortly before the diagnosis changes "confirmed" to "the doctor thinks so".
    Tests           Each one is marked as planned or as already done.
    Not discussed   A symptom that could be urgent gets the fixed advice to contact the practice, or 112 if it is severe
                    or gets worse. Only if the doctor says nothing with the same words after the patient told it.

Nothing disappears silently: everything that is left out is returned as a list, for a person to check. The Excel file is
never changed. To see the list, with Ollama running: python scripts/avatar_sources.py --patient D2N093
"""

import argparse
import json
import re
from pathlib import Path

from avatar_common import EXCEL, PROJECT, PROMPTS, ask_model, describe, json_object, load_rows

# Facts that say which illness it is, or why
COLUMNS = {
    "Diagnosis": ["Name", "Brief explanation"],
    "Medication": ["What for"],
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
AROUND = 2  # lines before and after


def stems(text: str) -> set[str]:
    """The first five letters of the important words, so that "breath" and "breathing" are the same."""
    return {word[:5] for word in re.findall(r"[a-z]{4,}", text.lower()) if word not in HARMLESS}


def load_lines(person: dict) -> list[dict]:
    """The conversation, as lines with turn_id, speaker and transcript."""
    for conversation in json.loads((PROJECT / "data" / "train.json").read_text(encoding="utf-8")):
        if conversation["id"] == person["Full name in SIMORD"]:
            return conversation["transcript"]
    return []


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


def corrected(patient: str, rows: list[dict]) -> tuple[list[dict], set[str]]:
    """The rows with the corrections of a person, and the ids of the corrected ones."""
    found = json.loads((PROJECT / "web" / "corrections.json").read_text(encoding="utf-8"))["patients"].get(patient, {})
    new = {number: entry for number, entry in found.items() if entry.get("new")}
    if unknown := set(found) - set(new) - {row["id"] for row in rows}:
        raise SystemExit(f"Error: web/corrections.json names rows of {patient} that do not exist: {sorted(unknown)}")
    result = []
    for row in rows:
        if found.get(row["id"], {}).get("remove"):
            continue
        facts = row["facts"] | found.get(row["id"], {}).get("facts", {})
        result.append(row | {"facts": {name: value for name, value in facts.items() if value}, "first": bool(found.get(row["id"], {}).get("first"))})
    result += [{"id": number, **entry["new"], "facts": entry["facts"], "first": False} for number, entry in new.items()]
    return result, set(found)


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
    everything = load_lines(person)
    if not everything:
        raise SystemExit(f"Error: the conversation {person['Full name in SIMORD']} is not in data/train.json")
    lines, review = with_patient(everything), []
    rows, by_hand = corrected(person["Conversation"], rows)
    checked = [row if row["id"] in by_hand else check_row(model, row, lines, review) for row in rows]
    result = [row for row in checked if row]
    for row in result:
        if row["sheet"] in ("Lab", "Imaging"):
            row["facts"]["Status"] = "already done" if "already done" in row["facts"].get("What", "") else "planned, not done yet"
    by_person = [row for row in result if row["sheet"] == "Not discussed"]
    if not by_person:
        return result + not_discussed(model, lines, review), review
    # A person has already decided in web/corrections.json which ones the patient should hear. The others are only listed.
    for row in not_discussed(model, lines, []):
        if row["lines"] not in {mine["lines"] for mine in by_person}:
            review.append(f"Not told, because web/corrections.json already names such symptoms: {describe([row])} (line {row['lines']}).")
    return [row for row in result if row["sheet"] != "Not discussed"] + by_person, review


def load_visit(model: str, excel: Path, patient: str) -> tuple[dict, list[dict], list[str]]:
    """Like load_rows, but with the checks above, and a list of what a person should check."""
    person, rows = load_rows(excel, patient)
    rows, review = doctor_only(model, person, rows)
    for line in review:
        print(f"[to check] {line}", flush=True)
    return person, rows, review


def main() -> None:
    parser = argparse.ArgumentParser(description="Show what is left out, and why.")
    parser.add_argument("--model", default="qwen3:14b")
    parser.add_argument("--patient", nargs="+", default=["D2N093"])
    args = parser.parse_args()
    for patient in args.patient:
        print(f"\n{patient}")
        load_visit(args.model, EXCEL, patient)


if __name__ == "__main__":
    main()

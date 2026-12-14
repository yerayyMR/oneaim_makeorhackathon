"""Step 6: the questions that this patient can click on, with their answers in all languages: answers.json in the folder of the run.

Nobody wrote these questions or answers by hand, and they are different for every patient:
    Questions   The model writes them from the rows of this patient's Excel (prompts/avatar_questions.txt). Fixed rules check them.
    Answers     Made by the same steps and checks as the live ones (avatar_answer.py). A question without a good answer is dropped.
    Safety      If the doctor named warning signs, "When should I call the doctor?" is always there, in fixed words.
                If fewer than LEAST questions are left, general ones are added, such as "Which medicines do I take?".
Afterwards, "avatar_website.py --only-record" records the voice and the face for them, so that the avatar starts to speak at once.
All other questions are answered live.
"""

import argparse
import json
import re

from avatar_answer import PLAIN_QUESTION, answer_kindly, clickable, word_list
from avatar_common import EXCEL, PROMPTS, RESULTS, ask_model, describe, json_object, note, numbers, patient_id, row_list, third_person
from avatar_explain import patient_words
from avatar_language import LANGUAGES, OWN, forget, from_english, medicine_names, plain, translate_reply
from avatar_sources import load_visit, stems

MOST, LEAST = 7, 4
WHEN = "When should I call the doctor?"
ADVICE = re.compile(r"^\s*(can|could|should|may|must|is it (safe|dangerous|okay|ok)|am i allowed)\b", re.IGNORECASE)


def problem_of(question: str, rows: list[dict]) -> str | None:
    """Why a question of the model can't be used, or None."""
    words = question.split()
    if not 3 <= len(words) <= 14 or not question.endswith("?") or not PLAIN_QUESTION.match(question):
        return "not one short question"
    if third_person(question, rows):
        return "not in the words of the patient"
    # "What is Lasix for?" is fine without "I" or "my", because it names something from this patient's record.
    names = " ".join(next(iter(row["facts"].values()), "") for row in rows)
    named = stems(question) & stems(names) or set(re.findall(r"[a-z]*\d\w*", question.lower())) & set(re.findall(r"[a-z]*\d\w*", names.lower()))
    if not named and not re.search(r"\b(i|my|me)\b", question, re.IGNORECASE):
        return "names nothing from the record of this patient"
    if patient_words() & set(re.findall(r"[a-z]+", question.lower())):
        return "names the patient"
    if ADVICE.search(question):
        return "asks for advice"
    if numbers(question) - numbers(" ".join(row["facts"].get(name, "") for row in rows for name in ("Name", "What"))):
        return "contains a number"
    if word_list(question):
        return "sounds like an emergency"
    return None if rows else "no row"


def questions_for(model: str, rows: list[dict], lines: list[str]) -> list[str]:
    """The questions of the model that pass the rules, each about other rows."""
    usable = [row for row in rows if row["sheet"] not in ("Key messages", "Action Taken")]
    if not usable:
        return []
    item = json_object(question={"type": "string"}, rows=row_list(usable))
    reply = ask_model(
        model,
        (PROMPTS / "avatar_questions.txt").read_text(encoding="utf-8").strip(),
        f"Rows:\n{describe(usable)}",
        json_object(questions={"type": "array", "items": item, "maxItems": 10}),
        longest=1200,
    )
    found, used = [], set()
    for entry in (reply or {"questions": []})["questions"]:
        question, cited = " ".join(entry["question"].split()), set(entry["rows"])
        problem = problem_of(question, [row for row in usable if row["id"] in cited])
        if problem is None and cited <= used:
            problem = "its rows already have a question"
        if problem:
            lines.append(f"- not used: {question} ({problem})")
            continue
        used |= cited
        found.append(question)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="Write and answer the questions that this patient can click on.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    person, rows, _ = load_visit(args.model, EXCEL, patient_id())
    general, rejected = clickable(rows), []
    wanted = questions_for(args.model, rows, rejected)
    by_model = set(wanted)
    warnings = {row["id"] for row in rows if row["sheet"] == "Warning Signs"}
    answers, lines = {}, []

    def add(question: str) -> None:
        if len(answers) >= MOST or plain(question) in map(plain, answers):
            return
        told: set[str] = set()
        reply = answer_kindly(args.model, question, person, rows, told, until=float("inf"))
        if reply["type"] != "record" or "rejected (" in reply["why"]:
            rejected.append(f"- not used: {question} (no good answer: {reply['type']}; {reply['why']})")
            return
        if any(set(reply["rows"]) == set(other["rows"]) for other in answers.values()):
            rejected.append(f"- not used: {question} (another question already has this answer)")
            return
        answers[question] = {"told": sorted(told), "rows": reply["rows"], "reply": reply}

    if warnings:  # first, so that there is always room for it
        add(WHEN)
    for question in wanted:
        add(question)
    for question in general:
        if len(answers) < LEAST:
            add(question)
    if WHEN in answers:  # on the page, it stands at the end
        answers[WHEN] = answers.pop(WHEN)

    own = json.loads(OWN.read_text(encoding="utf-8")) if OWN.exists() else {"texts": [], "words": {}}
    own["texts"] = [entry for entry in own["texts"] if not entry["id"].endswith(".question")]
    for number, (question, found) in enumerate(answers.items(), start=1):
        reply = found.pop("reply")
        found["replies"] = {language: translate_reply(args.model, reply, language, rows) for language in ("en", *LANGUAGES)}
        if question in by_model:
            # Without a usable translation, the page shows the question in English.
            entry = {language: from_english(args.model, question, language, medicine_names(rows))[0] or question for language in LANGUAGES}
            own["texts"].append({"id": f"ask_{number}.question", "en": question} | entry)
        else:
            entry = {}
        lines += ["", f"{question}   [{'written by the model' if question in by_model else 'general question'}; {', '.join(reply['rows']) or 'no row'}; {reply['why']}]"]
        lines += [f"    {code}: {(entry.get(code, '') + ' -> ').removeprefix(' -> ')}{text['text']}" for code, text in found["replies"].items()]
    OWN.write_text(json.dumps(own, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    forget()
    about = f"Questions and answers made by {args.model} from the Excel of this run. NOT YET APPROVED by a person with medical knowledge."
    (RESULTS / "answers.json").write_text(json.dumps({"about": about, "answers": answers}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    note("5c_answers", ["=== 5c. The questions that this patient can click on, with their answers: please check them", *(lines or ["none"]), "", *rejected])
    print("\n".join(lines + rejected))


if __name__ == "__main__":
    main()

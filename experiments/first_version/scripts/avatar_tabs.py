"""Make the texts of the website's tabs from the Excel, once and in advance: web/record_<patient>_excel.json

Started by scripts/submit_tabs.sh. The website shows the file as it is; nothing is made while the patient waits.

Who writes what:
    The program   copies the names of medicines and tests, doses, how often, how long, dates and whether something is new.
                  The warning signs are said in the same fixed words as in the video. The diary: see avatar_diary.py.
    The model     writes the short sentences, such as what the doctor thinks. avatar_answer.py checks them against their rows;
                  after three failures, the rows are read out in fixed words.
    A person      wrote the titles and fixed remarks (web/tab_texts.json) and the explanations of words (web/words.json).
                  Other words are explained by the model, see avatar_explain.py.
German and Spanish are translated and checked by avatar_language.py. Texts without a usable translation stay in English.

What the doctor saw or heard in the examination is left out: the tabs only say that there was an examination. The avatar tells
it if the patient asks. If web/record_<patient>.json exists, its card "When to call", its invented examples, its questions and
its button for the video are taken over. When to call for help is a safety text, so a person's words and translations come first.

Also writes runs/avatar/<patient>/tabs_text.txt: every text with its rows, for a person with medical knowledge. Afterwards,
set "checked" to true in the file, and the page no longer calls the tabs a draft.
"""

import argparse
import json
import re
from pathlib import Path

from avatar_answer import written_reply
from avatar_common import ASK_DOCTOR, EXCEL, MESSAGES, PROJECT, describe, friendly, load_words, spoken_warnings, third_person, unexplained, visit_row
from avatar_diary import phrase, plan, tab
from avatar_explain import explain, prepared_word
from avatar_language import LANGUAGES, fixed_translation, from_english, medicine_names, stored
from avatar_medicines import combinations, how_to_take, instructions, short_name, value, with_combination
from avatar_sources import load_visit, stems

FIXED = json.loads((PROJECT / "web" / "tab_texts.json").read_text(encoding="utf-8"))
EXAMINATION = re.compile(r"\bexam(ination)?\b", re.IGNORECASE)
RESULT = re.compile(r"\b(checked|reviewed|vital signs|results?|tests?|x-?ray|ct|mri|labs?|ecg|ekg|ultrasound|records)\b", re.IGNORECASE)
OLD = "(pre-existing"
# Questions for the buttons if the patient has no file that was written by hand
QUESTIONS = {
    "visits": ("What did the doctor find?", "Diagnosis"),
    "medicines": ("Which medicines do I take?", "Medication"),
    "tests": ("Which tests do I need?", "Lab"),
    "diagnoses": ("What did the doctor find?", "Diagnosis"),
    "appointments": ("Which appointments do I need?", "Follow-up"),
}


class Writer:
    """Writes and translates the texts, and keeps a list for the person who checks them."""

    def __init__(self, model: str, rows: list[dict]):
        self.model, self.medicines, self.log = model, medicine_names(rows), []
        self.known: dict[str, dict] = {}
        self.told = {word["short"] for word in load_words() if word.get("short")}  # the tabs explain words in their own way

    def copied(self, text: str, rows: list[dict], how: str = "copied") -> dict:
        """A text from the Excel or from fixed words, in all languages."""
        text = text.strip()
        text = text[:1].upper() + text[1:]
        if text not in self.known:
            self.known[text] = {"en": text} | {language: self.translate(text, language) for language in LANGUAGES}
        self.log.append((how, text, rows))
        return self.known[text]

    def translate(self, text: str, language: str) -> str:
        if found := fixed_translation(text, language):
            return found
        for name, words in stored()["words"].items():  # "Omeprazole" alone: the name that a person wrote
            if text.lower() == name.lower():
                return words[language][0][:1].upper() + words[language][0][1:]
        if found := phrase(text, language):  # "40 milligrams, once a day"
            return found[:1].upper() + found[1:]
        found, problem = from_english(self.model, text, language, self.medicines)
        if found is None:
            self.log.append((f"NOT TRANSLATED ({language}: {problem})", text, []))
        return found or text

    def say(self, question: str, rows: list[dict], include: str = "", must: tuple = (), never: tuple = (), words: int = 0) -> dict:
        """A short text of the model about these rows."""
        wanted = {"id": "tab", "text": "", "include": include, "must": list(must), "never": list(never), "words": words}
        reply = written_reply(self.model, question, wanted, rows, question, self.told)
        return self.copied(reply["text"], rows, "READ OUT, the model failed" if "rows read out" in reply["why"] else "written by the model")


def fixed(key: str) -> dict:
    return FIXED["texts"][key]


def lines_of(rows: list[dict]) -> str:
    return ", ".join(dict.fromkeys(row["lines"] for row in rows if row["lines"]))


def card(title: str, rows: list[dict], **content) -> dict:
    return {"title": fixed(title), "lines": lines_of(rows)} | content


def name_of(text: str) -> str:
    """The name of a test or appointment without its remarks: "Chest X-ray (already done, normal)" is "Chest X-ray"."""
    return friendly(text).rstrip(" .")


def without_findings(row: dict) -> dict:
    """"Examination: 3/6 systolic murmur" becomes "Examination"."""
    what = row["facts"].get("What", "")
    if not EXAMINATION.search(what.split(":")[0]) or ":" not in what:
        return row
    return row | {"facts": row["facts"] | {"What": f"{what.split(':')[0]} (done)"}}


def dose_of(row: dict) -> str:
    """"40 milligrams, once a day", or all that is known, with the remark that the rest has to be asked."""
    dose, often, long = value(row, "Dose"), value(row, "How often"), value(row, "How long")
    if row["facts"].get("New / changed / discontinued") == "discontinued":
        return long or "Please ask your doctor before you take it again."
    if dose and often:
        return ", ".join(part for part in (dose, often, ("for " if long[:1].isdigit() else "") + long) if part)
    return how_to_take(row)


def medicine_name(row: dict) -> str:
    """With the second name in brackets: "Lasix (furosemide)"."""
    found = re.match(r"[^(]+\((?:[A-Za-z-]+)\)", row["facts"]["Name"])
    return found.group() if found else friendly(row["facts"]["Name"])


def today(writer: Writer, by_sheet: dict) -> list[dict]:
    medicines = [row for row in by_sheet["Medication"] if row["facts"].get("New / changed / discontinued") != "discontinued"]
    items = [writer.copied(f"{short_name(row)}: {dose_of(row)}", [row]) for row in medicines]
    items += [writer.say("What should I do at home?", [row]) for row in by_sheet["Behavior & Aids"]]
    warnings = by_sheet["Warning Signs"]
    calls = [writer.copied(with_combination(spoken_warnings([row]), medicines), [row], "fixed words") for row in warnings]
    cards = [card("to_do", medicines + by_sheet["Behavior & Aids"], items=items)] if items else []
    return cards + [card("when_to_call", warnings, urgent=True, items=calls or [fixed("no_warnings")])]


def visits(writer: Writer, person: dict, by_sheet: dict) -> list[dict]:
    rows = [[fixed("why_you_came"), writer.say("Why did I go to the doctor?", [visit_row(person)])]]
    if done := [without_findings(row) for row in by_sheet["Action Taken"]]:
        rows.append([fixed("checked"), writer.say(
            "What was checked at my visit, and were the results normal?", done, words=60,
            include="What was examined or tested, and whether the results were normal, if the rows say so. Leave out measured values.",
        )])  # fmt: skip
    diagnoses = [row for row in by_sheet["Diagnosis"] if not row["facts"].get("Confirmed / ruled out", "").startswith("ruled out")]
    current = [row for row in diagnoses if OLD not in row["facts"]["Name"]] or diagnoses
    if current:
        rows.append([fixed("thinks"), writer.say(
            "What did the doctor find?", current, words=70, include="Every diagnosis in the rows, with the cause if the doctor named one, and how sure the doctor is.",
        )])  # fmt: skip
    medicines = by_sheet["Medication"]
    plan = medicines + [row for row in by_sheet["Lab"] + by_sheet["Imaging"] if row["facts"]["Status"] != "already done"] + by_sheet["Follow-up"] + by_sheet["Behavior & Aids"]
    if plan:
        rows.append([fixed("plan"), writer.say(
            "What is the plan after my visit?", plan, words=90, must=tuple(re.escape(short_name(row).split()[0]) for row in medicines),
            include="Every medicine with only its name and whether it is new, changed, continues or stops, every planned test, every appointment, and what to do at home. No doses.",
        )])  # fmt: skip
    points = [row for row in by_sheet["Unexplained Symptoms"] if unexplained(row)] + by_sheet["Not discussed"]
    if points:
        rows.append([fixed("still_ask"), writer.say(
            ASK_DOCTOR, points, words=80, must=("112",) if by_sheet["Not discussed"] else (),
            include="Every symptom in the rows, and that the patient should ask about it. If a row says to contact the practice and when to call 112, say all of it.",
        )])  # fmt: skip
    used = done + current + plan + points
    return [card("this_visit", used, table={"rows": rows})]


def medicines(writer: Writer, by_sheet: dict) -> list[dict]:
    mine = by_sheet["Medication"]
    table = [
        [
            writer.copied(medicine_name(row), [row]),
            writer.copied(dose_of(row), [row]),
            writer.say(f"What do I take {short_name(row)} for?", [row]) if value(row, "What for") else fixed("not_said"),
            fixed(row["facts"].get("New / changed / discontinued", "continued").split()[0].strip(",")),
        ]
        for row in mine
    ]
    remarks = list(combinations(mine).values())
    for row in mine:
        if warning := instructions(row["facts"]["Name"]).get("warning"):
            remarks.append(f"{short_name(row)}: {warning} This comes from the instructions for the medicine, not from your doctor.")
    end = [writer.copied(remark, mine, "fixed words") for remark in remarks]
    # Insulin that is only mentioned with the diabetes: without it, the list looks as if it were no longer needed.
    insulin = [row for row in by_sheet["Diagnosis"] if "insulin" in describe([row]).lower()]
    if insulin and not any("insulin" in row["facts"]["Name"].lower() for row in mine):
        end.insert(0, writer.say("Do I use insulin, and what did the doctor plan for it?", insulin, must=("insulin",)))
    content = {"table": {"columns": [fixed(key) for key in ("medicine", "how_to_take", "what_for", "at_this_visit")], "rows": table}} if mine else {"note": fixed("no_medicines")}
    if end:
        content["end"] = {language: " ".join(text[language] for text in end) for language in ("en", *LANGUAGES)}
    return [card("your_medicines", mine + insulin, **content, print=bool(mine))]


def tests(writer: Writer, by_sheet: dict) -> list[dict]:
    every = by_sheet["Lab"] + by_sheet["Imaging"]
    planned = [row for row in every if row["facts"]["Status"] != "already done"]
    finished = [row for row in every if row not in planned]
    cards = []
    if planned:
        table = [
            [
                writer.copied(name_of(row["facts"]["What"]), [row]),
                writer.copied(value(row, "When"), [row]) if value(row, "When") else fixed("not_said"),
                writer.say("What is this test for?", [row]) if value(row, "Why") else fixed("not_said"),
            ]
            for row in planned
        ]
        cards.append(card("planned", planned, table={"columns": [fixed("test"), fixed("when"), fixed("what_for")], "rows": table}))
    names = [stems(name_of(row["facts"]["What"])) for row in finished]
    for row in by_sheet["Action Taken"]:  # results that are not in the sheets of the tests
        name = row["facts"]["What"].split(":")[0]
        if ":" in row["facts"]["What"] and RESULT.search(name) and not EXAMINATION.search(name) and not any(found and found <= stems(name) for found in names):
            finished.append(row)
    if finished:
        table = []
        for row in finished:
            name = re.sub(r"\s*\b(checked|reviewed)\b", "", name_of(row["facts"]["What"]).split(":")[0])
            table.append([
                writer.copied(name, [row]),
                writer.say(f"What did this show: {name}?", [row], include="Only the result, in simple words. Leave out measured values if the row says what they mean."),
            ])  # fmt: skip
        cards.append(card("done", finished, table={"columns": [fixed("test"), fixed("doctor_said")], "rows": table}))
    return cards or [card("test", [], note=fixed("no_tests"))]


def meaning(writer: Writer, row: dict) -> dict:
    """The diagnosis in simple words, if possible the ones of a person."""
    name = name_of(row["facts"]["Name"])
    names = sorted((n for word in load_words() for n in word["names"]), key=len, reverse=True)
    known = next((n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", name, re.IGNORECASE)), None)
    if known:
        word = next(word for word in load_words() if known in word["names"])
        return writer.copied(word.get("short") or prepared_word(known)["text"].removesuffix(MESSAGES["explain_after"]), [row], "explained by a person")
    found = explain(writer.model, name)
    if found["type"] != "explained":
        return fixed("ask_meaning")
    return writer.copied(found["text"].removesuffix(MESSAGES["explain_after"]), [row], "explained by the model")


def diagnoses(writer: Writer, by_sheet: dict) -> list[dict]:
    mine = sorted(by_sheet["Diagnosis"], key=lambda row: 0 if row["first"] else 3 if row["facts"].get("Confirmed / ruled out", "").startswith("ruled out")
                  else 2 if OLD in row["facts"]["Name"] else 1)  # fmt: skip
    if not mine:
        return [card("your_diagnoses", [], note=fixed("no_diagnoses"))]
    table = [
        [
            writer.copied(name_of(row["facts"]["Name"]), [row]),
            writer.say(
                f"What did my doctor say about this: {name_of(row['facts']['Name'])}?", [row],
                include="Whether the doctor is sure, only thinks so, or ruled it out"
                + (", and that it was already known before" if OLD in row["facts"]["Name"] else "") + ". Then the explanation in the row.",
            ),
            meaning(writer, row),
        ]
        for row in mine
    ]  # fmt: skip
    return [card("your_diagnoses", mine, table={"columns": [fixed("diagnosis"), fixed("doctor_said"), fixed("simple_words")], "rows": table})]


def appointments(writer: Writer, by_sheet: dict) -> list[dict]:
    mine = by_sheet["Follow-up"]
    if not mine:
        return [card("coming_up", [], note=fixed("no_appointments"))]

    def cell(row: dict, column: str) -> dict:
        return writer.copied(value(row, column), [row]) if value(row, column) else fixed("not_said")

    only_what = [row | {"facts": {k: v for k, v in row["facts"].items() if k.startswith("What")}} for row in mine]
    table = [[writer.say("What is planned next, and what is it for?", [short]), cell(row, "With whom"), cell(row, "When")] for row, short in zip(mine, only_what)]
    return [card("coming_up", mine, table={"columns": [fixed("what"), fixed("with_whom"), fixed("when")], "rows": table})]


def make_tabs(model: str, patient: str) -> tuple[dict, str]:
    person, rows, review = load_visit(model, EXCEL, patient)
    sheets = ("Medication", "Lab", "Imaging", "Follow-up", "Diagnosis", "Action Taken", "Behavior & Aids", "Warning Signs", "Unexplained Symptoms", "Not discussed")
    by_sheet = {sheet: [row for row in rows if row["sheet"] == sheet] for sheet in sheets}
    writer = Writer(model, rows)
    made = {
        "today": lambda: today(writer, by_sheet),
        "visits": lambda: visits(writer, person, by_sheet),
        "medicines": lambda: medicines(writer, by_sheet),
        "tests": lambda: tests(writer, by_sheet),
        "diagnoses": lambda: diagnoses(writer, by_sheet),
        "appointments": lambda: appointments(writer, by_sheet),
    }
    by_hand = PROJECT / "web" / f"record_{patient}.json"
    old = json.loads(by_hand.read_text(encoding="utf-8")) if by_hand.exists() else {"tabs": []}
    tabs = []
    for name, make in made.items():
        print(f"  {name}", flush=True)
        writer.log.append(("TAB", name, []))
        cards = make()
        before = [c for tab in old["tabs"] if tab["id"] == name for c in tab["cards"]]
        if calls := [c for c in before if c.get("urgent")]:
            cards = [c for c in cards if not c.get("urgent")] + calls
        questions = list(dict.fromkeys(question for c in before for question in c.get("ask", [])))
        if not before and name in QUESTIONS and by_sheet[QUESTIONS[name][1]]:
            questions = [QUESTIONS[name][0]]
        if questions:
            cards[0]["ask"] = questions
        tabs.append({"id": name, "name": FIXED["tabs"][name], "cards": cards + [c for c in before if c.get("invented")]})
    print("  diary", flush=True)
    writer.log.append(("TAB", "diary", []))
    diary, remarks = plan(patient, rows, model, lambda text: writer.copied(text, []))
    writer.log += [("what to track", remark, None) for remark in remarks]
    tabs.append(tab(diary))
    result = {
        "about": f"The tabs of the website for {person['Patient']}, made from the Excel by {model} with scripts/avatar_tabs.py. The columns are explained in "
        "web/record_D2N093.json. To correct a text, change it here. A person with medical knowledge must compare it with "
        f"runs/avatar/{patient}/tabs_text.txt and then set 'checked' to true. Until then, the page calls the tabs a draft.",
        "patient": patient,
        "generated": True,
        "checked": False,
        "tabs": tabs,
    }
    if old.get("video"):
        result["video"] = old["video"]
    return result, report(patient, person, rows, review, writer)


def report(patient: str, person: dict, rows: list[dict], review: list[str], writer: Writer) -> str:
    """For the person who checks the tabs: every text, its translations and its rows."""
    strange = [text for how, text, _ in writer.log if how != "TAB" and third_person(text)]
    failed = [(how, text) for how, text, _ in writer.log if how.startswith(("READ OUT", "NOT TRANSLATED"))]
    used = {row["id"] for _, _, found in writer.log for row in found or []}
    missing = [row for row in rows if row["id"] not in used]
    lines = [f"{patient}, {person['Patient']}: the tabs of the website", "NOT YET APPROVED by a person with medical knowledge", ""]
    lines += ["=== Please look at these first"]
    lines += [f"- {how}: {text}" for how, text in failed] + [f"- talks about the patient as a third person: {text}" for text in strange]
    lines += [f"- not in the tabs: {describe([row])}" for row in missing] + [f"- {line}" for line in review]
    for how, text, found in writer.log:
        if how == "TAB":
            lines += ["", f"=== {text}"]
        elif found is None:
            lines += ["", f"{how}: {text}"]
        elif not how.startswith("NOT TRANSLATED"):
            lines += ["", f"{text}   [{how}]"] + [f"    {language}: {writer.known[text][language]}" for language in LANGUAGES]
            lines += [f"    <- {describe([row])}" + (f" (line {row['lines']})" if row["lines"] else "") for row in found]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the texts of the website's tabs from the Excel.")
    parser.add_argument("--model", default="qwen3:14b")
    parser.add_argument("--patient", nargs="+", required=True)
    parser.add_argument("--overwrite", action="store_true", help="also if the file exists, perhaps with corrections by a person")
    args = parser.parse_args()
    reserved = json.loads((PROJECT / "data" / "excel_split.json").read_text(encoding="utf-8"))["test"]
    failed = []
    for patient in args.patient:
        print(f"\n=== {patient}", flush=True)
        output = PROJECT / "web" / f"record_{patient}_excel.json"
        if patient in reserved:
            print("skipped: reserved for the final test")
            continue
        if output.exists() and not args.overwrite:
            print(f"skipped: {output.name} exists, use --overwrite")
            continue
        try:
            tabs, check = make_tabs(args.model, patient)
        except Exception as error:  # the other patients still get their tabs
            print(f"Error: {error!r}", flush=True)
            failed.append(patient)
            continue
        folder: Path = PROJECT / "runs" / "avatar" / patient
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "tabs_text.txt").write_text(check, encoding="utf-8")
        output.write_text(json.dumps(tabs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(check)
    if failed:
        raise SystemExit(f"Error: no tabs for {', '.join(failed)}")


if __name__ == "__main__":
    main()

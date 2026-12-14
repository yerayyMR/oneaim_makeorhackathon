"""The diary tab of the website: which medicines the patient ticks off every day, and what they measure at home.

What belongs in the diary comes from the Excel, for every patient:
    Medicines   copied by the program, with how many times a day. Those that the doctor stopped, and chemotherapy, are left out.
    Measuring   The model reads what the doctor asked the patient to do at home and chooses from KINDS, such as weight or blood
                pressure. A choice only counts if its row is about this topic, and if a second look agrees. Fixed rules look for
                the same: they are the backup if the model fails or misses something.
    When to call   The instruction of the doctor about this value, in the same words as elsewhere. The program knows no limits of
                   its own. It only points to the instruction if the doctor said "if it goes up" and the last value is higher.
avatar_tabs.py does this once in advance, with the model. If a patient has no such tab yet, the website makes one with the
fixed rules only, so there is always a backup.

What the patient enters is saved on this machine only, in runs/avatar/<patient>/diary.json. That folder is not in Git. The
avatar does not read it.
"""

import json
import re
import threading
from datetime import date, timedelta
from pathlib import Path

from avatar_common import PROJECT, ask_model, describe, json_object, load_prepared, spoken_warnings
from avatar_language import LANGUAGES, fixed_translation, stored
from avatar_medicines import short_name, value

TEXTS = json.loads((PROJECT / "web" / "tab_texts.json").read_text(encoding="utf-8"))
DAYS_BACK = 400
# topic: the row must be about it. asked: the doctor surely asks the patient to measure it at home. fields: name, smallest and
# largest possible value (to catch typing mistakes, not to judge health), and decimals.
KINDS = {
    "weight": {
        "topic": r"\bweigh(ing|s)?\b(?!t)|\bweight\b",
        "asked": r"\bweigh (daily|yourself|every|each)|\b(measure|check|track|monitor|log|record)\w*\b.{0,25}\bweight\b",
        "unit": "kg", "fields": [("weight", 20, 350, 1)], "up": True,
    },
    "blood_pressure": {
        "topic": r"\bblood pressure\b",
        "asked": r"\b(measur|check|track|monitor|log|record)\w*\b.{0,30}\bblood pressure\b(?! (medic|tablet|pill|monitor))",
        "unit": "mmHg", "fields": [("upper", 50, 260, 0), ("lower", 30, 160, 0)], "up": False,
    },
    "blood_sugar": {
        "topic": r"\bblood (sugar|glucose)\b",
        "asked": r"\b(measur|check|track|monitor|log|record)\w*\b.{0,30}\bblood (sugar|glucose)\b|\bblood (sugar|glucose)\b.{0,15}\b(self-)?(monitoring|testing)\b",
        "unit": "mg/dL", "fields": [("blood_sugar", 20, 700, 0)], "up": False,
    },
    "temperature": {
        "topic": r"\b(temperature|fever)\b",
        "asked": r"\b(measur|check|take|track|monitor|log|record)\w*\b.{0,20}\btemperature\b",
        "unit": "°C", "fields": [("temperature", 33, 43, 1)], "up": False,
    },
    "peak_flow": {
        "topic": r"\bpeak[ -]?flow\b", "asked": r"\bpeak[ -]?flow\b.{0,40}\b(measur|record|log|check)|\b(measur|record|log|check)\w*\b.{0,30}\bpeak[ -]?flow\b",
        "unit": "L/min", "fields": [("peak_flow", 50, 900, 0)], "up": False,
    },
    "pain": {
        "topic": r"\bpain\b", "asked": r"\b(track|monitor|log|record|diary)\w*\b.{0,20}\bpain\b",
        "unit": "0-10", "fields": [("pain", 0, 10, 0)], "up": False,
    },
    "symptoms": {
        "topic": r"\bsymptoms?\b|\bmonitor", "asked": r"\b(monitor|track|log|record|watch)\w*\b.{0,15}\bsymptoms?\b",
        "unit": "", "fields": [("symptoms", 0, 3, 0)], "up": False,
    },
}  # fmt: skip
ASKING_SHEETS = {"Behavior & Aids", "Follow-up", "Medication"}
TWICE = re.compile(r"\bmorning\b.*\bevening\b|\btwice (a day|daily)\b", re.IGNORECASE)
GOES_UP = re.compile(r"\b(goes|go|going|went) up\b|\b(gain|increase|rise)", re.IGNORECASE)
NOT_AT_HOME = re.compile(r"chemotherapy|infusion|intravenous", re.IGNORECASE)


# --- What belongs in the diary ---


def phrase(text: str, language: str) -> str | None:
    """"40 milligrams, once a day" in another language, made by fixed rules, or None if a part is not known."""
    parts = []
    for part in text.split(", "):
        for pattern, words in TEXTS["phrases"].items():
            if match := re.fullmatch(pattern, part, re.IGNORECASE):
                parts.append(match.expand(words[language]))
                break
        else:
            return None
    return ", ".join(parts)


def in_languages(text: str) -> dict:
    """Without the model: what a person or a fixed rule can translate. The rest stays in English."""
    text = text[:1].upper() + text[1:]
    found = {"en": text}
    for language in LANGUAGES:
        names = next((words[language][0] for name, words in stored()["words"].items() if name.lower() == text.lower()), None)
        made = fixed_translation(text, language) or names or phrase(text, language) or text
        found[language] = made[:1].upper() + made[1:]
    return found


def times_a_day(often: str) -> int:
    """How many times a day, or 0 if it is not a fixed number: as needed, once a week, or not mentioned."""
    often = often.lower()
    if re.search(r"as needed|up to|\d ?- ?\d times|week|month|not mentioned", often):
        return 0
    for pattern, number in ((r"\bonce (a day|daily|per day|every day)", 1), (r"\btwice (a day|daily|per day)", 2)):
        if re.search(pattern, often):
            return number
    if match := re.search(r"\b(\d) times (a day|daily|per day)", often):
        return min(int(match[1]), 6)
    if match := re.search(r"\bevery (\d+) hours", often):
        return max(1, min(24 // int(match[1]), 6))
    return 0


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "medicine"


def medicines(rows: list[dict], translate=in_languages) -> list[dict]:
    found = {}
    for row in rows:
        facts = row["facts"]
        if row["sheet"] != "Medication" or facts.get("New / changed / discontinued") == "discontinued" or NOT_AT_HOME.search(facts["Name"]):
            continue
        name, dose, often = short_name(row), value(row, "Dose"), value(row, "How often")
        how = ", ".join(part for part in (dose, often) if part)
        found.setdefault(slug(name), {
            "id": slug(name), "name": translate(name), "how": translate(how) if how else TEXTS["texts"]["not_said"],
            "times": times_a_day(facts.get("How often", "")), "row": row["id"],
        })  # fmt: skip
    return list(found.values())


def by_rules(rows: list[dict]) -> dict[str, dict]:
    """The kind and its row, found without the model. Only what to do at home: the other sheets also have checks at the practice."""
    found = {}
    for row in rows:
        if row["sheet"] == "Behavior & Aids":
            text = " ".join(v for k, v in row["facts"].items() if k.startswith(("What", "How long")))
            for kind, settings in KINDS.items():
                if kind not in found and re.search(settings["asked"], text, re.IGNORECASE):
                    found[kind] = row
    return found


def by_model(model: str, rows: list[dict]) -> dict[str, dict]:
    """The kinds that the model finds. Each one is checked by a rule (the topic) and by a second look."""
    asking = [row for row in rows if row["sheet"] in ASKING_SHEETS]
    if not asking:
        return {}
    by_id = {row["id"]: row for row in asking}
    reply = ask_model(
        model,
        "You read what a doctor asked a patient to do after a visit. Choose what the patient has to measure or write down regularly AT HOME, "
        "so that a diary can be prepared.\n"
        "- Only if the doctor asked the patient to do it themselves. A test at the practice, a goal such as 'lower your blood pressure', "
        "a medicine against something, or 'keep weight off the foot' does not count.\n"
        "- 'symptoms': only if the doctor asked to watch or note the symptoms.\n"
        "- Most patients have nothing to measure. Then the list is empty.\n"
        "Fields:\n- items: the kind, and the id of the row that asks for it.\nAnswer with JSON only.",
        f"Rows:\n{describe(asking)}",
        json_object(items={"type": "array", "items": json_object(kind={"type": "string", "enum": list(KINDS)}, row={"type": "string", "enum": list(by_id)})}),
        longest=400,
    )
    found = {}
    for item in (reply or {"items": []})["items"]:
        kind, row = item["kind"], by_id[item["row"]]
        if kind in found or not re.search(KINDS[kind]["topic"], describe([row]), re.IGNORECASE):
            continue
        verdict = ask_model(
            model,
            "Did the doctor ask the patient to measure or write down this value regularly at home? Say no if the row is only about a goal, "
            "a medicine, a test at the practice, or something else.\nFields:\n- asked: true or false.\nAnswer with JSON only.",
            f"Row:\n{describe([row])}\n\nValue: {kind.replace('_', ' ')}",
            json_object(asked={"type": "boolean"}),
            longest=100,
        )
        if verdict and verdict["asked"]:
            found[kind] = row
    return found


def instruction(patient: str, kind: str, rows: list[dict], translate) -> tuple[dict | None, bool]:
    """What the doctor said about when to call because of this value, and whether that is "if it goes up"."""
    mine = [row for row in rows if row["sheet"] == "Warning Signs" and re.search(KINDS[kind]["topic"], row["facts"].get("Symptom", ""), re.IGNORECASE)]
    if not mine:
        return None, False
    ids = [row["id"] for row in mine]
    text = next((a["text"] for a in load_prepared(patient) if a.get("fixed") and a["rows"] == ids), spoken_warnings(mine))
    return translate(text), KINDS[kind]["up"] and any(GOES_UP.search(row["facts"]["Symptom"]) for row in mine)


def plan(patient: str, rows: list[dict], model: str | None = None, translate=in_languages) -> tuple[dict, list[str]]:
    """The diary of a patient, and remarks for the person who checks it. Without a model, only the fixed rules are used."""
    sure, chosen, remarks = by_rules(rows), {}, []
    if model:
        try:
            chosen = by_model(model, rows)
        except OSError as error:
            remarks.append(f"the model was not available, so only the fixed rules were used: {error}")
    values = []
    for kind in KINDS:
        if kind not in sure and kind not in chosen:
            continue
        row = sure.get(kind) or chosen[kind]
        how = "the model and the rules" if kind in sure and kind in chosen else "only the rules" if kind in sure else "ONLY THE MODEL, please check"
        remarks.append(f"{kind}, found by {how if model else 'the rules'}: {describe([row])} (line {row['lines']})")
        rule, up = instruction(patient, kind, rows, translate)
        settings = KINDS[kind]
        values.append({
            "id": kind, "name": TEXTS["diary"][kind], "unit": settings["unit"], "times": 2 if TWICE.search(describe([row])) else 1,
            "fields": [{"id": f, "name": TEXTS["diary"][f], "min": low, "max": high, "decimals": d} for f, low, high, d in settings["fields"]],
            "rule": rule, "warn_if_up": up, "row": row["id"],
        })  # fmt: skip
    return {"medicines": medicines(rows, translate), "values": values}, remarks


def tab(diary: dict) -> dict:
    return {"id": "diary", "name": TEXTS["tabs"]["diary"], "cards": [], "diary": diary}


# --- What the patient enters ---


class Diary:
    """The entries of one patient: {"2026-12-13": {"lasix": [1], "weight": [82.4]}}. Saved after every change."""

    def __init__(self, file: Path, diary: dict):
        self.file, self.busy = file, threading.Lock()
        self.allowed = {m["id"]: ("medicine", max(1, m["times"])) for m in diary["medicines"]}
        self.allowed |= {v["id"]: ("value", v) for v in diary["values"]}
        self.days: dict[str, dict] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}

    def problem(self, day, item, entry) -> str | None:
        """Why an entry is refused, or None. entry: a list of numbers, or None to delete it."""
        try:
            wanted = date.fromisoformat(day)
        except (TypeError, ValueError):
            return "no date"
        if not date.today() - timedelta(days=DAYS_BACK) <= wanted <= date.today() + timedelta(days=1):  # the patient's clock may be ahead
            return "the date is too far away"
        if item not in self.allowed:
            return "not in this diary"
        if entry is None:
            return None
        if not isinstance(entry, list) or any(isinstance(n, bool) or not isinstance(n, int | float | None) for n in entry):
            return "not a list of numbers"
        kind, settings = self.allowed[item]
        if kind == "medicine":
            return None if len(entry) == 1 and entry[0] in range(1, settings + 1) else "impossible number"
        fields = settings["fields"] * settings["times"]
        if len(entry) != len(fields) or all(n is None for n in entry):
            return "wrong number of values"
        size = len(settings["fields"])
        for start in range(0, len(entry), size):  # upper and lower blood pressure belong together
            if len({n is None for n in entry[start : start + size]}) > 1:
                return "a value is missing"
        return None if all(n is None or field["min"] <= n <= field["max"] for n, field in zip(entry, fields)) else "impossible number"

    def write(self, day: str, item: str, entry: list | None) -> str | None:
        if problem := self.problem(day, item, entry):
            return problem
        with self.busy:
            mine = {key: value for key, value in self.days.get(day, {}).items() if key != item}
            if entry is not None:
                mine[item] = entry
            days = {key: value for key, value in self.days.items() if key != day} | ({day: mine} if mine else {})
            self.save(dict(sorted(days.items())))
        return None

    def clear(self) -> None:
        with self.busy:
            self.save({})

    def save(self, days: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        new = self.file.with_suffix(".new")  # a stopped program leaves no half file behind
        new.write_text(json.dumps(days, indent=1), encoding="utf-8")
        new.replace(self.file)
        self.days = days

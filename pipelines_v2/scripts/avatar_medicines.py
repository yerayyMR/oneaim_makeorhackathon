"""Say how to take a medicine, in fixed words, so that no dose can be invented or forgotten.

The doctor's words come first. Only if the doctor did not say how much or how often, the official instructions are used
(web/medicines.json), and the patient always hears that this is not from the doctor. Without instructions, the patient is
told to ask. Medicines of the same group, such as ibuprofen and Aleve, always come with the warning not to combine them.
"""

import json
import re

from avatar_common import PROJECT, friendly

NOT_FROM_DOCTOR = "This comes from the instructions for the medicine, not from your doctor."
ASKS_HOW = re.compile(
    r"\bhow (much|many|often|long|do i (take|use)|should i (take|use)|to (take|use))\b|\b(dose|dosage|when do i take|times a day)\b", re.IGNORECASE
)


def instructions(name: str) -> dict:
    """The entry of web/medicines.json for a medicine, or an empty one."""
    for medicine in json.loads((PROJECT / "web" / "medicines.json").read_text(encoding="utf-8"))["medicines"]:
        if any(re.search(rf"\b{re.escape(known)}\b", name, re.IGNORECASE) for known in medicine["names"]):
            allowed = medicine.get("how_for", medicine["names"])
            if not any(re.search(rf"\b{re.escape(known)}\b", name, re.IGNORECASE) for known in allowed):
                return {key: value for key, value in medicine.items() if key != "how"}
            return medicine
    return {}


def short_name(row: dict) -> str:
    return friendly(row["facts"]["Name"]).split(",")[0]


def value(row: dict, column: str) -> str:
    """What the doctor said, or an empty text."""
    found = row["facts"].get(column, "")
    if found.startswith("not mentioned"):
        return ""
    found = re.sub(r"\s*\((\d+ (?:tablet|capsule|puff|drop)s?)\)", r", \1", found)  # the only brackets that matter
    return friendly(found)


def how_to_take(row: dict) -> str:
    dose, often, long = value(row, "Dose"), value(row, "How often"), value(row, "How long")
    often = re.sub(r"^as needed\b", "when you need it", often)
    text = []
    if dose or often:
        text.append(f"Your doctor said: {', '.join(part for part in (dose, often, ('for ' if long[:1].isdigit() else '') + long) if part)}.")
    elif long:
        text.append(f"Your doctor said for how long: {long}.")
    if dose and often:
        return " ".join(text)
    missing = "how much to take, or how often" if not dose and not often else "how much to take" if not dose else "how often to take it"
    if how := instructions(row["facts"]["Name"]).get("how"):
        text.append(f"Your doctor didn't say {missing}. The instructions for the medicine say: {how} {NOT_FROM_DOCTOR}")
    elif row["facts"].get("New / changed / discontinued") == "continued":
        text.append("Please keep taking it as before, and ask your doctor if you aren't sure.")
    else:
        text.append(f"Your doctor didn't say {missing}, so please ask your doctor or pharmacist.")
    return " ".join(text)


def spoken_medicine(row: dict) -> str:
    """Everything that the patient needs to know about one medicine."""
    facts, name = row["facts"], short_name(row)
    status = facts.get("New / changed / discontinued", "")
    if "chemotherapy" in facts["Name"].lower():
        long = value(row, "How long")
        return f"Your chemotherapy with {name} continues{', ' + long if long else ''}."
    if status == "discontinued":
        plan = value(row, "How long")
        return f"{name}: the plan is to stop or pause it{', ' + plan if plan else ''}."
    start = {"new": f"{name} is a new medicine.", "changed": f"The dose of {name} was changed.", "renewed": f"You get {name} again."}
    text = [start.get(status, f"You keep taking {name}.")]
    if purpose := value(row, "What for"):
        small = purpose if purpose[1:2].isupper() else purpose[:1].lower() + purpose[1:]
        text.append(f"It's for {small}.")
    text.append(how_to_take(row))
    if warning := instructions(facts["Name"]).get("warning"):
        text.append(f"Important: {warning} This warning also comes from the instructions, not from your doctor.")
    return " ".join(text)


def combinations(rows: list[dict]) -> dict[str, str]:
    """For the id of a medicine: the warning not to take it together with an earlier one of the same group."""
    first, result = {}, {}
    for row in rows:
        if row["sheet"] != "Medication" or row["facts"].get("New / changed / discontinued") == "discontinued":
            continue
        group, name = instructions(row["facts"]["Name"]).get("group"), short_name(row)
        if group in first and first[group] != name:
            other = first[group]
            result[row["id"]] = (
                f"Please don't take {name} and {other} together. Both are {group}, and together they can harm your stomach. If you "
                f"switch to {name}, stop taking {other}. This also comes from the instructions for the medicine, not from your doctor."
            )
        elif group:
            first[group] = name
    return result


def with_combination(text: str, rows: list[dict]) -> str:
    """The text, with the warning if it names a medicine that must not be combined and does not warn yet."""
    by_id = {row["id"]: row for row in rows}
    for number, warning in combinations(rows).items():
        if re.search(rf"\b{re.escape(short_name(by_id[number]))}\b", text, re.IGNORECASE) and warning not in text and "not both" not in text:
            text = f"{text} {warning}"
    return text


def asked_medicine(question: str, rows: list[dict]) -> dict | None:
    """The medicine in a question such as "How do I take Aleve?", or None. A question about two of them goes to the model."""
    if not ASKS_HOW.search(question):
        return None
    found = []
    for row in rows:
        if row["sheet"] == "Medication":
            names = {short_name(row).lower(), *(n.lower() for n in instructions(row["facts"]["Name"]).get("names", []))}
            names |= {w.lower() for w in re.findall(r"[A-Za-z]{5,}", re.sub(r"\([^)]*\)", "", row["facts"]["Name"]))}
            if any(re.search(rf"\b{re.escape(name)}\b", question, re.IGNORECASE) for name in names):
                found.append(row)
    return found[0] if len(found) == 1 else None

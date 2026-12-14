"""The facts of this visit, for the tabs, the video and the answers: only from the checked Excel (summary_checked.xlsx).

check_excel.py has compared this file with the conversation. The programs that use load_visit() never read the conversation.
The safety rule stands here, too: nothing may tell the patient to change a medicine on their own.
"""

import re
import sys
from pathlib import Path

import openpyxl
from avatar_common import EMERGENCY_WORDS, load_rows, stems  # noqa: F401  (other programs take stems from here)

STATUS = "Confirmed / ruled out"
THINKS = "the doctor thinks so"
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
# The same as an instruction: "double the ibuprofen", but not "call if your weight increases"
DO_CHANGE = (
    r"\b(increas(e|ing)|rais(e|ing)|doubl(e|ing)|reduc(e|ing)|decreas(e|ing)|lower(ing)?|stop(ping)?|skip(ping)?|paus(e|ing)|hold(ing)?|adjust(ing)?|"
    r"chang(e|ing)|switch(ing)?|start(ing)?|restart(ing)?|resum(e|ing)|discontinu(e|ing)|titrat(e|ing)|escalat(e|ing)|add(ing)?|"
    r"tak(e|ing) (more|less|another|extra|an extra|an additional|a second|two|a higher|a lower))\b"
)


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


def asks_to_change(text: str, medicines: set[str]) -> bool:
    """Is there an instruction to change a medicine? The medicine must follow within four words, without a comma in between."""
    names = "|".join(rf"\b{re.escape(name)}\b" for name in sorted(medicines))
    medicine = MEDICINE.pattern + (f"|{names}" if names else "")
    return bool(
        re.search(rf"{DO_CHANGE}(\s+[\w'-]+){{0,4}}?\s+({medicine})", text, re.IGNORECASE)
        or re.search(rf"({medicine})\s+(should|can|could|may|must|has to|needs to) be (\w+ )?(increased|raised|doubled|reduced|decreased|lowered|stopped|paused|changed|adjusted)\b", text, re.IGNORECASE)
    )


def load_visit(model: str, excel: Path, patient: str) -> tuple[dict, list[dict], list[str]]:
    """The patient, the checked rows, and the list of all changes for the person who reads the texts. model: not needed here."""
    if not excel.exists():
        sys.exit(f"Error: {excel} is missing. check_excel.py makes it, so please start prepare.sh")
    person, rows = load_rows(excel, patient)
    changes = list(openpyxl.load_workbook(excel, read_only=True)["Changes"].iter_rows(min_row=2, values_only=True))
    review = [f"{rule}, {row}{', ' + column if column else ''}: \"{before}\"" + (f" -> \"{after or 'nothing'}\"" if after != before else "") + f". {why} (line {line})"
              for rule, row, column, before, after, line, why in (change[:7] for change in changes)]  # fmt: skip
    return person, [row | {"first": False} for row in rows], review

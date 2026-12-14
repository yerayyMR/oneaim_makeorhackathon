"""Step 2: check MedGemma's Excel against the conversation, and write the checked Excel: summary_checked.xlsx.

    summary.xlsx            exactly what MedGemma wrote. It is never changed.
    summary_checked.xlsx    a copy that only the rules below change. Every changed cell is yellow and has a note with the old text, and
                            the sheet "Changes" lists each change with its rule, the old and the new text, and the line.

This is the only program after make_excel.py that reads the conversation. The tabs, the video, the answers and the website take the facts
about the patient only from the checked Excel. So everything that the patient hears about the visit stands in one file.

The rules are the same for every patient. They soften, remove or mark; they never write a new medical fact:
    Emergency number    911 becomes 112, because the website is made for Germany.
    Pre-existing        "(pre-existing)" after an illness that the doctor lists as medical history.
    Dictation           What the doctor only dictates after the patient has left is removed: a video must not be the first to tell it.
    Only the patient    A diagnosis or reason that only the patient said is removed.
    Not said            A part of an explanation that the doctor did not say is removed: a number that nobody said, an earlier result
                        of a test that is only planned, or words that nobody used if the model finds no line of the doctor for them.
    Told                If the doctor only asked about something and the patient answered, the part starts with "told by the patient:". So no
                        text presents it as a finding of the doctor.
    Not needed          The patient does not have to hear everything that the doctor asked or thought about. Removed are: what the patient does not
                        have ("no fever"), the list of reasons why an illness was ruled out, and "no suicidal thoughts".
    Sensitive           Suicidal thoughts and self-harm are only left out if the "no" belongs directly to them. "Suicidal thoughts without a
                        plan" means that the patient has them. Then no rule removes anything of this fact, and a person must look at it.
    Not an instruction  "What to do at home" needs a line in which the doctor asks for it.
    Certainty           "I think" or "probably" before a diagnosis, anywhere in what the doctor says, changes "confirmed" to "the doctor
                        thinks so".
    Test                Each test is marked as planned or done. The result of a done test is copied from the sheet "Action Taken".
    Key message         It needs a line of the doctor, and all its numbers must have been said.
    SAFETY              Nothing may tell the patient to change a medicine on their own, see avatar_sources.py.
    Not discussed       The only row that can be added: a symptom that could be urgent and that the doctor never spoke about, with the
                        fixed advice to contact the practice, or 112.
    To check            Nothing is changed, but a person should look at it.

The model only looks for the line in which the doctor says something. The program then checks that the line is really one of the doctor.
What the conversation has and the Excel does not is only listed in the report, also earlier illnesses, and tests or appointments that stand
only in a key message. Nothing is added because of it.
"""

import argparse
import json
import re

import openpyxl
from avatar_common import (
    EXCEL, HARMLESS, MODEL_EXCEL, NUMBER_WORDS, PROMPTS, RESULTS, TOLD, UNCERTAIN, ask_model, join_pieces, json_object, load_rows, note, numbers, patient_id,
    pieces, stems,
)  # fmt: skip
from avatar_language import medicine_names
from avatar_sources import CONDITION, STATUS, THINKS, asks_to_change, changes_medicine, safe_instruction
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill

# Facts that say which illness it is, or why
COLUMNS = {"Diagnosis": ["Name", "Brief explanation"], "Medication": ["What for", "Side effects"], "Lab": ["Why"], "Imaging": ["Why"]}
TESTS = ("Lab", "Imaging")
PLANNED, DONE = "planned, not done yet", "already done"
UNSURE = re.compile(r"\b(i think|i do think|my guess|i believe|probably|likely|looks like|seems|suspect)\b", re.IGNORECASE)
# "I think we should check your blood pressure" is a plan and says nothing about how sure the doctor is.
PLAN = re.compile(r"\b(check|test|look|order|treat|follow|refer|manage|control|should|need|want|monitor|talk|discuss|start|continue)\w*\b", re.IGNORECASE)
ASKS = re.compile(r"\b(do|did|have|are|were|had|can) you\b|\bany (history|family|previous|pain|other)\b|\bis (that|it|the)\b.*\?", re.IGNORECASE)
DICTATION = re.compile(r"\b(she|her|he|his|him|the patient|patient's|assessment|summarize|dragon)\b|-old\b", re.IGNORECASE)
USUAL = {"once", "twice", "daily", "tablet", "tablets", "milligram", "milligrams", "doctor", "call", "please"}  # in key messages
AROUND = 2  # lines before and after
# How a doctor gives an instruction. Without one of these words in the line, or next to it, it is none.
INSTRUCTS = re.compile(
    r"\b(want you to|like you to|wan na|you (should|need|must|can|have to|may)|try|make sure|keep|continue|let's|don't|do n't|do not|please|recommend|advise|"
    r"suggest|encourage|avoid|stay|limit|cut|stop|quit|start|reduce|watch|use|wear|take|put|apply|rest|ice|elevate|drink|eat|weigh|measure|monitor|"
    r"check|track|record|write|walk|exercis\w+|stretch\w*|sleep|hydrat\w+|wash|clean|change|bring|call|come|no (heavy|more|lifting|driving|smoking|alcohol))\b",
    re.IGNORECASE,
)
# What the doctor only asked about and did not find, such as "no fever". "No improvement" is different: it says how the patient is.
DENIED = re.compile(r"^\s*\(?\s*(no|not|none|denies|denied|denying|without|never|negative for|absence of)\b", re.IGNORECASE)
STATE = re.compile(r"\b(improv|better|control|chang|respon|relie|heal|cure)\w*", re.IGNORECASE)
SENSITIVE = re.compile(r"\bsuicid\w*|\bhomicid\w*|\bself[- ]?harm\w*|\b(hurt|harm|kill)(ing)? (your|him|her|them|one)?sel(f|ves)\b|\b(harm|risk|danger) to (self|others|yourself)\b", re.IGNORECASE)
# The "no" must belong directly to the thoughts: "no suicidal thoughts", "denies any thoughts of self-harm". In "suicidal thoughts without a plan",
# "no active suicidal thoughts" or "no longer suicidal", it does not, so these stay and a person must look at them.
DIRECT_NO = (
    r"(?:no|not|denie[sd]|denying|without|never|negative for|absence of|(?:does|do|did|is|are|has|have)n['’]t)\s+"
    r"(?:(?:have|having|any|signs? of|evidence of|thoughts? (?:of|about)|want(?:s|ing)? to|wish(?:es|ing)? to|desire to|risk of|or|of|to)\s+){0,4}"
    rf"(?:{SENSITIVE.pattern})(?!.*\b(?:but|except|although|though|however|until|unless|yet|now|currently|today|without|(?<!or )plans?|(?<!or )intent\w*)\b)"
)
NOT_SENSITIVE = re.compile(
    rf"^\W*(?:(?:and|but|also) )*(?:(?:the )?(?:patient|he|she|they|you) )?(?:(?:has|have|had|is|are|does|do|did|says?|states?|reports?|with) )?{DIRECT_NO}", re.IGNORECASE
)
NOT_SENSITIVE_END = re.compile(rf"\s+(?:(?:and|with|but) )*{DIRECT_NO}.*$", re.IGNORECASE)  # "depression without suicidal thoughts"
# What the patient does not do can matter: "not taking the tablets"
NOT_DOING = re.compile(r"^\s*\(?\s*(not|never) (\w+ly )?(yet )?(\w+ing|able|allowed|compliant|adherent|taken|used)\b|\b(adheren|complian)\w+", re.IGNORECASE)
DETAILS = {"Diagnosis": "Brief explanation", "Action Taken": "What", "Key messages": "Message", "Unexplained Symptoms": "Symptom"}
PAST = re.compile(r"\b(ago|last|latest|previous\w*|recent\w*|earlier|was|were|showed|came back)\b", re.IGNORECASE)

# --- Illnesses that the patient already had ---
HISTORY = re.compile(r"\b(past medical history|medical history|(past|known|prior|previous) history|history (significant |notable )?(of|for)|known (to have|case of))\b", re.IGNORECASE)
FAMILY = re.compile(r"\b(family|mother|father|parents?|brother|sister|grand\w+) (medical )?history\b", re.IGNORECASE)
# A new or worse illness is not an old one, also if the patient had the same illness before.
NEWLY = re.compile(r"\b(acute|exacerbat\w*|worse\w*|flare\w*|new|recurren\w*|decompensat\w*)\b", re.IGNORECASE)
WORSE = re.compile(r"\b(exacerbat\w*|worse\w*|flare\w*|decompensat\w*)\b", re.IGNORECASE)
# Where the medical history ends and the reason for this visit begins
AFTER_HISTORY = re.compile(r"\b(?:who )?(?:is |was )?(?:present(?:s|ing|ed)\b|comes? in\b|here (?:today )?(?:for|with)\b|coming in\b)", re.IGNORECASE)
TYPE = re.compile(r"\btype[ -]?(iii|ii|i|1|2|3|one|two|three)\b", re.IGNORECASE)
TYPES = {"i": "1", "one": "1", "ii": "2", "two": "2", "iii": "3", "three": "3"}
GENERAL = {"melli", "disea", "disor", "syndr", "condi", "type", "chron", "essen", "unspe"}  # "reflux disease" is the same as "reflux"
SAME = (  # two usual names of the same illness
    (r"\bhypertension\b", "high blood pressure"),
    (r"\b(gerd|gastroesophageal reflux|acid reflux)\b", "reflux"),
    (r"\b(hyperlipidemia|hypercholesterolemia)\b", "high cholesterol"),
)

Change = dict[str, str]


class Changes:
    """The list of all changes, for the sheet "Changes" and the report."""

    def __init__(self) -> None:
        self.found: list[Change] = []

    def add(self, rule: str, row: dict, column: str, before: str, after: str, why: str, line: str = "") -> None:
        self.found.append({"Rule": rule, "Row": row["id"], "Column": column, "MedGemma wrote": before, "Now": after, "Line no.": line or row["lines"] or "none", "Why": why})


def in_words(change: Change) -> str:
    """One line for the report."""
    start = f"{change['Rule']}, {change['Row']}{', ' + change['Column'] if change['Column'] else ''}: "
    middle = f"\"{change['MedGemma wrote']}\"" + (f" -> \"{change['Now']}\"" if change["Now"] != change["MedGemma wrote"] else "")
    return f"{start}{middle}. {change['Why']} (line {change['Line no.']})"


# --- The conversation ---


def with_patient(lines: list[dict]) -> list[dict]:
    """The lines until the patient has left. Afterwards, some doctors dictate their notes."""
    last = max((line["turn_id"] for line in lines if line["speaker"] != "DOCTOR"), default=0)
    start = next((n for n, line in enumerate(lines) if line["turn_id"] > last and DICTATION.search(line["transcript"])), len(lines))
    return lines[:start]


def is_question(text: str) -> bool:
    return len(text.split()) <= 40 and bool(ASKS.search(text) or text.rstrip().endswith("?") and len(text.split()) > 2)


def statements(lines: list[dict]) -> list[dict]:
    """What the doctor says, without the questions."""
    return [line for line in lines if line["speaker"] == "DOCTOR" and not is_question(line["transcript"])]


def text_of(lines: list[dict]) -> str:
    return " ".join(line["transcript"] for line in lines)


def numbered(lines: list[dict]) -> str:
    return "\n".join(f"{line['turn_id']} {line['speaker']}: {line['transcript']}" for line in lines)


def said_numbers(text: str) -> set[str]:
    """Like numbers(), also for "twenty five" (25), "one hundred and fifty" (150) and "seven point two" (7.2)."""
    words, found = re.findall(r"[a-z]+|\d+(?:\.\d+)?", text.lower()), numbers(text)
    known = NUMBER_WORDS | {"one": "1", "a": "1", "zero": "0", "oh": "0"}
    digit = [known.get(word, word if word[0].isdigit() else "") for word in words]
    for n, value in enumerate(digit):
        after = digit[n + 1] if n + 1 < len(digit) else ""
        if value.isdigit() and after.isdigit() and 20 <= int(value) <= 90 and int(value) % 10 == 0 and 1 <= int(after) <= 9:
            found.add(str(int(value) + int(after)))
        if value.isdigit() and n + 2 < len(words) and words[n + 1] == "point" and digit[n + 2].isdigit():
            found.add(f"{value}.{digit[n + 2]}")
        if words[n] == "hundred" and n and digit[n - 1].isdigit():
            base, rest = int(digit[n - 1]) * 100, [d for d in digit[n + 1 : n + 4] if d.isdigit()]
            found |= {str(base), *(str(base + int(d)) for d in rest[:1]), *([str(base + int(rest[0]) + int(rest[1]))] if len(rest) > 1 else [])}
    return found


def cited_lines(row: dict) -> set[int]:
    found = set()
    for first, last in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", row["lines"]):
        found |= set(range(int(first), int(last or first) + 1))
    return found


def with_line(row: dict, number: int) -> dict:
    """The row, also pointing to this line."""
    return row if number in cited_lines(row) else row | {"lines": ", ".join(part for part in (row["lines"], str(number)) if part)}


# --- The rules ---


def illness(text: str) -> set[str]:
    for pattern, usual in SAME:
        text = re.sub(pattern, usual, text, flags=re.IGNORECASE)
    return stems(text) - GENERAL


def kinds(text: str) -> set[str]:
    return {TYPES.get(found.lower(), found) for found in TYPE.findall(text)}


def history_text(line: dict) -> str:
    """What follows "past medical history" or "history of" in a line of the doctor, or an empty text."""
    text = line["transcript"]
    found = HISTORY.search(text)
    if line["speaker"] != "DOCTOR" or not found or FAMILY.search(text) or re.search(r"\b(no|any|without|denies|deny|not have an?)( \w+)?\s*$", text[: found.start()], re.IGNORECASE):
        return ""
    return AFTER_HISTORY.split(text[found.end() :])[0]


def old_illness(name: str, explanation: str, lines: list[dict]) -> int | None:
    """The line in which the doctor lists this illness as medical history, or None."""
    wanted = illness(name)
    if not wanted or "pre-existing" in name.lower() or NEWLY.search(name) or WORSE.search(explanation):
        return None
    for line in lines:
        after = history_text(line)
        if wanted <= illness(after) and (not kinds(name) or not kinds(after) or kinds(name) & kinds(after)):
            return line["turn_id"]
    return None


def unsure_line(name: str, row: dict, lines: list[dict]) -> int | None:
    """The line in which the doctor says "I think" or similar at most ten words before this diagnosis, or None.

    In the lines that MedGemma names, one word of the diagnosis is enough. MedGemma does not always name the right lines, so the rest of
    the conversation is searched, too. There, half of the words must fit, and the doctor must not only speak about a plan.
    """
    wanted, cited, said = stems(re.sub(r"\([^()]*\)", "", name)), cited_lines(row), statements(lines)
    for n, line in enumerate(said):
        # One sentence sometimes goes on in the next line.
        following = said[n + 1]["transcript"] if n + 1 < len(said) and said[n + 1]["turn_id"] == line["turn_id"] + 1 else ""
        for match in UNSURE.finditer(line["transcript"]):
            words = f"{line['transcript'][match.end() :]} {following}".split()[:10]
            common = wanted & stems(" ".join(words))
            if not common:
                continue
            first = next(i for i, word in enumerate(words) if stems(word) & common)
            if line["turn_id"] in cited or 2 * len(common) >= len(wanted) and not PLAN.search(" ".join(words[:first])):
                return line["turn_id"]
    return None


def not_confirmed(model: str, fact: str, words: list[str], row: dict, lines: list[dict]) -> list[str]:
    """Of the words that the patient used, but not the doctor: those that the doctor did not confirm in other words."""
    wanted = {word[:5] for word in words}
    near = cited_lines(row) | {line["turn_id"] for line in lines if wanted & stems(line["transcript"])}
    shown = [line for line in lines if any(abs(line["turn_id"] - n) <= AROUND for n in near)]
    item = json_object(word={"type": "string", "enum": words}, doctor_line={"type": "integer"}, confirmed={"type": "boolean"})
    reply = ask_model(
        model,
        (PROMPTS / "avatar_sources.txt").read_text(encoding="utf-8").strip(),
        f"Fact: {json.dumps(fact, ensure_ascii=False)}\nWords: {', '.join(words)}\n\nConversation:\n{numbered(shown)}",
        json_object(words={"type": "array", "items": item}),
    )
    said = {line["turn_id"] for line in statements(shown)}
    confirmed = {w["word"] for w in (reply or {"words": []})["words"] if w["confirmed"] and w["doctor_line"] in said}
    return [word for word in words if word not in confirmed]


def names_of_test(text: str) -> set[str]:
    """The words that name a test: "Hemoglobin A1c" gives "hemoglobin" and "a1c". If it only has general words, such as "Blood count", all of it."""
    text = re.sub(r"\([^()]*\)", "", text)
    found = {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if (re.search(r"\d", w) or len(w) > 4) and w not in ("blood", "level", "levels", "count", "tests", "panel", "repeat")}
    return found or {text.lower().strip()} - {""}


def same_test(text: str, names: set[str]) -> bool:
    whole = text.lower()
    return any(" " in b and b in whole or any(a == b or (re.search(r"\d", a) and re.search(r"\d", b) and (a in b or b in a)) for a in names_of_test(text)) for b in names)


def unsupported(model: str, topic: str, parts: dict[int, str], lines: list[dict]) -> tuple[set[int], set[int]]:
    """The numbers of the parts for which the model names no line of the doctor, and of those for which it only names a question."""
    item = json_object(part={"type": "integer"}, doctor_line={"type": "integer"}, supported={"type": "boolean"})
    reply = ask_model(
        model,
        (PROMPTS / "check_facts.txt").read_text(encoding="utf-8").strip(),
        f"Conversation:\n{numbered(lines)}\n\nTopic: {topic}\nParts:\n" + "\n".join(f"{n}. {text}" for n, text in parts.items()),
        json_object(parts={"type": "array", "items": item, "maxItems": 2 * len(parts)}),
    )
    doctor = {line["turn_id"] for line in lines if line["speaker"] == "DOCTOR"}
    good = {(p["part"], p["doctor_line"]) for p in (reply or {"parts": []})["parts"] if p["supported"] and p["doctor_line"] in doctor}
    said = {line["turn_id"] for line in statements(lines)}
    supported = {part for part, _ in good}
    return set(parts) - supported, (supported & set(parts)) - {part for part, line in good if line in said}


def without_unsaid(model: str, row: dict, column: str, lines: list[dict], planned: list[set[str]], changes: Changes) -> str:
    """The fact without the parts that the doctor did not say."""
    fact = row["facts"][column]
    parts = pieces(fact, False)
    texts = {n: part.strip(" ()") for n, part in enumerate(parts) if re.search(r"[A-Za-z]{3}", part)}
    everybody, all_numbers, doctor = stems(text_of(lines)), said_numbers(text_of(lines)) | {"1"}, [line["transcript"] for line in statements(lines)]
    why: dict[int, str] = {}
    for n, text in texts.items():
        if new := numbers(text) - all_numbers:
            why[n] = f"Nobody said this number: {', '.join(sorted(new))}."
        elif PAST.search(text) and any(same_test(text, names) and not any(same_test(line, names) and PAST.search(line) for line in doctor) for names in planned):
            why[n] = "This test is only planned, so it has no earlier result."
    asked: set[int] = set()
    if left := {n: text for n, text in texts.items() if n not in why}:
        missing, asked = unsupported(model, row["facts"].get("Name") or row["facts"].get("What", ""), left, lines)
        for n in sorted(missing):
            unknown = sorted({word for word in re.findall(r"[a-z]{4,}", left[n].lower()) if stems(word) - everybody})
            if unknown:
                why[n] = f"Nobody said this, and no line of the doctor was found for it: {', '.join(unknown)}."
            else:  # all words were said, so the model may be wrong. Better a question for a person than a lost fact.
                changes.add("To check", row, column, left[n], left[n], "The model found no line in which the doctor says this. It is NOT changed.")
    if why:
        shorter = join_pieces(parts, set(why))
        changes.add("Not said", row, column, fact, shorter, " ".join(f'"{texts[n]}": {reason}' for n, reason in why.items()))
        fact = shorter
    # A bracket belongs to the words before it, so it gets no mark of its own.
    # What the doctor also says in their own words stays a finding of the doctor.
    own = stems(" ".join(doctor))
    asked = {n for n in asked if column == "Brief explanation" and not (stems(texts[n]) and stems(texts[n]) <= own) and parts[n][0] != "(" and not parts[n].strip().lower().startswith(TOLD.strip())}
    if asked:
        marked = [re.sub(r"^(\s*)", lambda match: match[1] + TOLD, part, count=1) if n in asked else part for n, part in enumerate(parts)]
        marked = join_pieces(marked, set(why))
        changes.add("Told", row, column, fact, marked, "The doctor only asked about this, and the patient answered. It is no finding of the doctor.")
        fact = marked
    return fact


def without_details(row: dict, changes: Changes) -> str:
    """The fact without what the patient does not need to hear."""
    column = DETAILS[row["sheet"]]
    fact = row["facts"].get(column, "")
    if not fact or fact.startswith("not mentioned"):
        return fact
    parts = pieces(fact, False)
    for n, part in enumerate(parts):
        start = NOT_SENSITIVE_END.split(part)[0]  # no groups are wanted here, so only the text before it is used
        if not NOT_SENSITIVE.search(part.strip()) and start.strip(" ()") and start != part and not SENSITIVE.search(start):
            parts[n] = start
    sensitive = {n for n, part in enumerate(parts) if SENSITIVE.search(part)}
    wrong = {n for n in sensitive if NOT_SENSITIVE.search(parts[n].strip())}
    if sensitive - wrong:
        changes.add("To check", row, column, fact, fact, "IMPORTANT: a sensitive topic, and the text does not clearly say that the patient does not have it. Nothing is removed. Please read this fact and the conversation.")
        return fact
    why = ["The doctor asked about this, and the patient does not have it."] if wrong else []
    if row["sheet"] == "Diagnosis":
        if row["facts"].get(STATUS, "").startswith("ruled out"):
            wrong, why = set(range(len(parts))), ["It is enough to hear that this was ruled out. The results of tests have their own place."]
        elif denied := {n for n, part in enumerate(parts) if DENIED.search(part) and not STATE.search(part) and not NOT_DOING.search(part)} - wrong:
            wrong, why = wrong | denied, ["This only says what is not there or not wanted, so the patient does not need to hear it."]
    if not wrong and join_pieces(parts, set()) == join_pieces(pieces(fact, False), set()):
        return fact
    why = why or ["The doctor asked about this, and the patient does not have it."]
    shorter = join_pieces(parts, wrong)
    changes.add("Not needed", row, column, fact, shorter, " ".join(why))
    return shorter


def without_patient_only(model: str, row: dict, column: str, lines: list[dict], changes: Changes) -> str:
    """The fact without the parts that only the patient said."""
    fact, doctor = row["facts"][column], stems(text_of(statements(lines)))
    patient = stems(text_of([line for line in lines if line["speaker"] != "DOCTOR"]))
    words = [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", fact.lower())) if stems(w) & (patient - doctor)]
    if not words or not (wrong := not_confirmed(model, fact, words, row, lines)):
        return fact
    parts = pieces(fact, column == "Name")
    places = {n for n, part in enumerate(parts) if any(re.search(rf"\b{re.escape(word)}\b", part, re.IGNORECASE) for word in wrong)}
    shorter = join_pieces(parts, places)
    changes.add("Only the patient", row, column, fact, shorter, f"Only the patient said: {', '.join(wrong)}.")
    return shorter


def instruction_line(model: str, text: str, lines: list[dict]) -> int | None:
    """The line in which the doctor gives this instruction, or None."""
    reply = ask_model(
        model,
        (PROMPTS / "check_instruction.txt").read_text(encoding="utf-8").strip(),
        f"Conversation:\n{numbered(lines)}\n\nInstruction from the record:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(doctor_line={"type": "integer"}, given={"type": "boolean"}),
        longest=100,
    )
    if not reply or not reply["given"]:
        return None
    near = [line for line in lines if line["speaker"] == "DOCTOR" and abs(line["turn_id"] - reply["doctor_line"]) <= 1]
    here = [line for line in near if line["turn_id"] == reply["doctor_line"]]
    return reply["doctor_line"] if here and INSTRUCTS.search(text_of(near)) else None


def key_message_problem(model: str, row: dict, lines: list[dict]) -> str:
    """Why a key message can't be used, or an empty text."""
    message, doctor = row["facts"].get("Message", ""), statements(lines)
    if not any(line["turn_id"] in cited_lines(row) for line in doctor):
        return "It names no line in which the doctor says this."
    if new := numbers(message) - said_numbers(text_of(lines)) - {"112"}:
        return f"Nobody said this number: {', '.join(sorted(new))}."
    patient = stems(text_of([line for line in lines if line["speaker"] != "DOCTOR"]))
    words = [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", message.lower())) if stems(w) & (patient - stems(text_of(doctor))) and w not in USUAL]
    if words and (wrong := not_confirmed(model, message, words, row, lines)):
        return f"Only the patient said: {', '.join(wrong)}."
    return ""


def result_of(row: dict, rows: list[dict]) -> str:
    """The result of a test that was already done, as it stands in "Action Taken": "Chest X-ray reviewed: no pneumonia" gives "no pneumonia"."""
    if found := re.search(r"already done, ([^)]+)\)", row["facts"].get("What", "")):
        return found[1]
    name = stems(re.sub(r"\([^()]*\)", "", row["facts"].get("What", "")))
    results = []
    for other in rows:
        title, colon, result = other["facts"].get("What", "").partition(":")
        if other["sheet"] == "Action Taken" and colon and name and name <= stems(title):
            results.append(result.strip(" ."))
    return "; ".join(results)


def check_row(model: str, row: dict, rows: list[dict], lines: list[dict], planned: list[set[str]], medicines: set[str], changes: Changes) -> dict | None:
    """The row after all rules, or None if it is removed."""
    row = row | {"facts": dict(row["facts"])}
    facts, sheet, cited = row["facts"], row["sheet"], cited_lines(row)
    whole = "; ".join(f"{name}: {value}" for name, value in facts.items() if not value.startswith("not mentioned"))

    def remove(rule: str, why: str) -> None:
        changes.add(rule, row, "", whole, "removed", why)

    if cited and lines and min(cited) > lines[-1]["turn_id"]:
        return remove("Dictation", "The doctor only dictated this after the patient had left.")
    if sheet in DETAILS:
        facts[DETAILS[sheet]] = without_details(row, changes)
        if not facts[DETAILS[sheet]]:
            if sheet != "Diagnosis":
                return None  # the list already says why
            facts[DETAILS[sheet]] = "not mentioned"
    if sheet == "Key messages":
        if problem := key_message_problem(model, row, lines):
            return remove("Key message", problem)
    if sheet == "Behavior & Aids":
        line = instruction_line(model, facts.get("What", ""), lines)
        if line is None:
            return remove("Not an instruction", "No line was found in which the doctor asks the patient to do this.")
        row = with_line(row, line)
    if sheet == "Diagnosis" and not facts.get(STATUS, "").startswith("ruled out"):
        if line := old_illness(facts["Name"], facts.get("Brief explanation", ""), lines):
            changes.add("Pre-existing", row, "Name", facts["Name"], f"{facts['Name']} (pre-existing)", "The doctor lists it as medical history.", str(line))
            facts["Name"] = f"{facts['Name']} (pre-existing)"
    for column in COLUMNS.get(sheet, []):
        if facts.get(column, "not mentioned").startswith("not mentioned"):
            continue
        if SENSITIVE.search(facts[column]):  # without_details() has left it there, so no other rule may remove it
            continue
        facts[column] = without_patient_only(model, row, column, lines, changes)
        if column == "Name" and not facts[column]:
            return None  # the list already says why
        if column != "Name" and facts[column]:
            facts[column] = without_unsaid(model, row, column, lines, planned, changes)
        if not facts[column]:
            facts[column] = "not mentioned"
    if sheet == "Diagnosis" and facts.get(STATUS, "").startswith("confirmed") and "(pre-existing" not in facts["Name"]:
        if line := unsure_line(facts["Name"], row, lines):
            changes.add("Certainty", row, STATUS, facts[STATUS], THINKS, 'The doctor says "I think", "probably" or similar.', str(line))
            facts[STATUS] = THINKS
            row = with_line(row, line)
    if sheet in TESTS:
        facts["Status"] = DONE if re.search(r"already done|done today", facts.get("What", "")) else PLANNED
        if facts["Status"] == DONE and (result := result_of(row, rows)):
            facts["Result"] = result

    if sheet == "Warning Signs" and changes_medicine(facts.get("What to do", ""), medicines):
        new = safe_instruction(facts["What to do"])
        changes.add("SAFETY", row, "What to do", facts["What to do"], new, "It sounds as if the patient should change a medicine alone. Please check what the doctor said.")
        facts["What to do"] = new
    elif sheet in ("Key messages", "Behavior & Aids", "Follow-up", "Unexplained Symptoms"):
        text = "; ".join(facts.values())
        if CONDITION.search(text) and asks_to_change(text, medicines):
            if sheet == "Key messages":
                return remove("SAFETY", "It sounds as if the patient should change a medicine alone.")
            changes.add("SAFETY", row, "", text, text, "It may sound as if the patient should change a medicine alone. It is NOT changed, so please read it.")
    return row


def softer_key_messages(rows: list[dict], changes: Changes) -> list[dict]:
    """A key message about a diagnosis that the doctor only thinks of must say so."""
    unsure = [stems(re.sub(r"\([^()]*\)", "", row["facts"]["Name"])) for row in rows if row["sheet"] == "Diagnosis" and row["facts"].get(STATUS, "").startswith((THINKS, "suspected"))]
    for row in rows:
        message = row["facts"].get("Message", "")
        if row["sheet"] == "Key messages" and not UNCERTAIN.search(message) and any(2 * len(names & stems(message)) >= len(names) > 0 for names in unsure):
            if medicine_names(rows) & set(re.findall(r"[a-z]+", message.lower())):
                continue  # "Take Lasix for heart failure" is about the medicine
            new = f"The doctor thinks: {message}"
            changes.add("Certainty", row, "Message", message, new, "The doctor only thinks that the patient has this illness.")
            row["facts"]["Message"] = new
    return rows


def not_discussed(model: str, patient: str, lines: list[dict], changes: Changes) -> list[dict]:
    """Symptoms that could be urgent and that the doctor did not address. They are not interpreted."""
    item = json_object(patient_line={"type": "integer"}, symptom={"type": "string"})
    reply = ask_model(model, (PROMPTS / "avatar_not_discussed.txt").read_text(encoding="utf-8").strip(), numbered(lines), json_object(symptoms={"type": "array", "items": item}))
    told = {line["turn_id"] for line in lines if line["speaker"] != "DOCTOR"}
    rows = []
    for found in (reply or {"symptoms": []})["symptoms"]:
        number, symptom = found["patient_line"], found["symptom"].strip(" .")
        if number not in told or not 1 <= len(symptom.split()) <= 12:
            continue
        row = {"id": f"Not discussed {len(rows) + 1}", "sheet": "Not discussed", "lines": str(number), "facts": {
            "Symptom that the patient told": symptom,
            "The doctor": "did not talk about it",
            "What to do": "contact the practice soon, and call 112 if it is severe or gets worse",
        }}  # fmt: skip
        # Better no remark than a wrong one: one common word in a later line of the doctor is enough.
        later = stems(text_of([line for line in lines if line["speaker"] == "DOCTOR" and line["turn_id"] > number]))
        if stems(symptom) & later or not stems(symptom):
            changes.add("To check", row | {"id": "no row"}, "", symptom, symptom, "It could be urgent. The doctor seems to talk about it later, so nothing is added. Please check this.")
            continue
        changes.add("Not discussed", row, "", "nothing", symptom, "It could be urgent, and the doctor did not talk about it. The patient hears to contact the practice.")
        rows.append(row)
    return rows[:2]


def perhaps_missing(model: str, rows: list[dict], lines: list[dict]) -> list[str]:
    """Only for the report: what the conversation has and the Excel does not."""
    # Not the key messages: a test or an appointment that stands only there is not in the tabs, so a person should see it.
    record = "\n".join("; ".join(row["facts"].values()) for row in rows if row["sheet"] != "Key messages")
    item = json_object(line={"type": "integer"}, what={"type": "string"})
    reply = ask_model(
        model,
        (PROMPTS / "check_missing.txt").read_text(encoding="utf-8").strip(),
        f"Conversation:\n{numbered(lines)}\n\nRecord:\n{record}",
        json_object(missing={"type": "array", "items": item, "maxItems": 6}),
        longest=600,
    )
    by_number, known = {line["turn_id"]: line for line in lines}, short_stems(record)
    result = [f"{found['what'].strip(' .')} (line {found['line']}: \"{by_number[found['line']]['transcript'][:120]}\")" for found in (reply or {"missing": []})["missing"]
              if found["line"] in by_number and found["what"].strip() and not (short_stems(found["what"]) and short_stems(found["what"]) <= known)]  # fmt: skip
    return history_missing(rows, lines) + result


def short_stems(text: str) -> set[str]:
    """Like stems(), also with words of three letters, such as "eye"."""
    return {word[:5] for word in re.findall(r"[a-z]{3,}", text.lower()) if word not in HARMLESS and word not in ("the", "and", "for", "you", "has", "his", "her", "was", "are")}


def history_missing(rows: list[dict], lines: list[dict]) -> list[str]:
    """Earlier illnesses that the doctor lists and that the Excel does not have, or only as something new. Found without a model."""
    result, names = [], [row["facts"].get("Name", "") for row in rows if row["sheet"] == "Diagnosis"]
    for line in lines:
        for name in history_of(line):
            wanted = illness(name)
            same = [known for known in names if illness(known) and (wanted <= illness(known) or illness(known) <= wanted)]
            fits = [known for known in names if len(wanted & illness(known)) * 2 >= len(wanted)] if not same else same
            if not fits:
                result.append(f"earlier illness: {name} (line {line['turn_id']})")
            elif all(NEWLY.search(known) for known in fits):
                result.append(f"earlier illness: {name}. The Excel only has it as \"{fits[0]}\", so no text says that the patient already had it (line {line['turn_id']})")
    return list(dict.fromkeys(result))


def history_of(line: dict) -> list[str]:
    """The illnesses in "a past medical history significant for diabetes, depression and reflux, who presents with ..."."""
    if is_question(line["transcript"]):
        return []
    after = history_text(line)
    after = re.sub(r"^\W*(is |was )?(significant |notable |remarkable |positive )?(for|of|includes?|including)?\b", "", after.strip(), flags=re.IGNORECASE)
    parts = [" ".join(part.split()).strip(" .") for part in re.split(r"[,;]|\band\b|\.\s", after)]
    return [part for part in parts if illness(part) and len(part.split()) <= 6]


def check(model: str, patient: str, rows: list[dict], lines: list[dict], changes: Changes) -> list[dict]:
    """All rules, in a fixed order."""
    planned = [names for row in rows if row["sheet"] in TESTS and "already done" not in row["facts"].get("What", "") and (names := names_of_test(row["facts"].get("What", "")))]
    medicines = medicine_names(rows)
    result = [new for row in rows if (new := check_row(model, row, rows, lines, planned, medicines, changes))]
    return softer_key_messages(result, changes) + not_discussed(model, patient, lines, changes)


# --- The new Excel ---

YELLOW, GRAY = PatternFill("solid", fgColor="FFF2A8"), PatternFill("solid", fgColor="E7E6E6")


def write_checked(patient: str, name: str, rows: list[dict], changes: Changes) -> None:
    """A copy of MedGemma's Excel with the checked facts. The column "Row" keeps the old number, so that the report still fits."""
    book, by_id = openpyxl.load_workbook(MODEL_EXCEL), {row["id"]: row for row in rows}
    logged = {(change["Row"], change["Column"]) for change in changes.found}
    for sheet in book.worksheets:
        header = [cell.value for cell in sheet[1]]
        if header[0] != "Conversation" or sheet.title == "Patients":
            continue
        ids = [f"{sheet.title} {n}" for n in range(1, sheet.max_row)]
        for n in range(len(ids), 0, -1):
            if ids[n - 1] not in by_id:
                sheet.delete_rows(n + 1)
        more = (["Status", "Result"] if sheet.title in TESTS else []) + ["Row"]
        for column, title in enumerate(more, start=len(header) + 1):
            sheet.cell(1, column, title).font = Font(bold=True)
        for number, row in enumerate((by_id[i] for i in ids if i in by_id), start=2):
            facts = row["facts"] | {"Line no.": row["lines"], "Row": row["id"]}
            for column, title in enumerate([*header, *more], start=1):
                if title in ("Conversation", "Patient", "Labeled in SIMORD?"):
                    continue
                cell, new = sheet.cell(number, column), facts.get(title, "")
                old = "" if cell.value is None else str(cell.value)
                if old == new:
                    continue
                cell.value = new or None
                if title in more:
                    cell.fill = GRAY
                    continue
                cell.fill, cell.comment = YELLOW, Comment(f"MedGemma wrote: {old or 'nothing'}", "check_excel.py")
                if title != "Line no." and (row["id"], title) not in logged:  # load_rows() has changed it
                    changes.add("Emergency number", row, title, old, new, "The website is made for Germany.")
    if added := [row for row in rows if row["sheet"] == "Not discussed"]:
        sheet = book.create_sheet("Not discussed")
        sheet.append(["Conversation", "Patient", *added[0]["facts"], "Line no.", "Row"])
        for row in added:
            sheet.append([patient, name, *row["facts"].values(), row["lines"], row["id"]])
            for cell in sheet[sheet.max_row]:
                cell.fill = YELLOW
    people = book["Patients"]
    for column, title in enumerate([cell.value for cell in people[1]], start=1):
        if title in book.sheetnames:  # the number of rows in each sheet
            people.cell(2, column, sum(row["sheet"] == title for row in rows))
    sheet = book.create_sheet("Changes", 0)
    titles = ["Rule", "Row", "Column", "MedGemma wrote", "Now", "Line no.", "Why"]
    sheet.append(titles)
    for change in changes.found:
        sheet.append([change[title] for title in titles])
    for letter, width in zip("ABCDEFG", (18, 24, 22, 60, 60, 14, 60)):
        sheet.column_dimensions[letter].width = width
    for line in sheet.iter_rows():
        for cell in line:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            cell.data_type = "s"  # a text that starts with "=" is no formula
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    new = EXCEL.with_suffix(".new.xlsx")
    book.save(new)
    new.replace(EXCEL)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check MedGemma's Excel against the conversation and write the checked Excel.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    patient, changes = patient_id(), Changes()
    lines = with_patient(json.loads((RESULTS / "conversation.json").read_text(encoding="utf-8"))["lines"])
    person, raw = load_rows(MODEL_EXCEL, patient)
    rows = check(args.model, patient, raw, lines, changes)
    missing = perhaps_missing(args.model, raw, lines)
    write_checked(patient, str(person["Patient"]), rows, changes)
    count = {rule: sum(change["Rule"] == rule for change in changes.found) for rule in dict.fromkeys(change["Rule"] for change in changes.found)}
    note("2_checked_excel", [
        "=== 2. From MedGemma's Excel to the checked Excel: please compare with the conversation",
        f"{len(raw)} rows before, {len(rows)} after. " + (", ".join(f"{rule}: {n}" for rule, n in count.items()) or "Nothing was changed."),
        "summary.xlsx is what MedGemma wrote. summary_checked.xlsx is what the tabs, the video and the answers use.", "",
        *([f"- {in_words(change)}" for change in changes.found] or ["- nothing"]),
        "", "Perhaps missing in the Excel. Nothing was added, so please check these:", *([f"- {text}" for text in missing] or ["- nothing found"]),
    ])  # fmt: skip
    for change in changes.found:
        print(f"[{in_words(change)}]", flush=True)
    for text in missing:
        print(f"[perhaps missing] {text}", flush=True)
    print(f"{len(raw)} rows before, {len(rows)} after. Checked Excel: {EXCEL}")


if __name__ == "__main__":
    main()

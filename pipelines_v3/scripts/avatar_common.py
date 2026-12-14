"""Shared by all programs of this folder: the files of this run, the Excel rows, the model, and the safety checks.

One run is one patient with one pipeline. Its files are all in one folder, for example pipelines_v3/results/medgemma_all/lawrence.
The environment variable PIPELINE_RESULTS names this folder; prepare.sh, start.sh and test.sh set it.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import openpyxl

PROJECT = Path(__file__).resolve().parent.parent
PROMPTS = PROJECT / "prompts"
if not os.environ.get("PIPELINE_RESULTS"):
    sys.exit("Error: PIPELINE_RESULTS is not set. Please use prepare.sh, start.sh or test.sh in the folder pipelines_v3")
RESULTS = Path(os.environ["PIPELINE_RESULTS"]).resolve()
MODEL_EXCEL = RESULTS / "summary.xlsx"  # exactly what MedGemma made from the conversation, see make_excel.py
EXCEL = RESULTS / "summary_checked.xlsx"  # the same after the fixed rules of check_excel.py. All later programs use this one.
WORDS = RESULTS / "words.json"  # explained by the model, see make_words.py
MESSAGES = json.loads((PROMPTS / "avatar_messages.json").read_text(encoding="utf-8"))
# Columns that the model does not need: the key, the name and our notes about the labels
SKIPPED_COLUMNS = {"Conversation", "Patient", "Line no.", "Labeled in SIMORD?", "Row"}

NUMBER_WORDS = {
    word: str(number)
    for number, word in enumerate(
        "two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split(),
        start=2,
    )
} | {
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
    "eighty": "80", "ninety": "90", "hundred": "100", "thousand": "1000",
}  # fmt: skip
ASK_DOCTOR = "What should I still ask my doctor?"


def capital(text: str) -> str:
    """With a capital letter at the beginning, except for names such as "iPhone"."""
    return text if text[1:2].isupper() else text[:1].upper() + text[1:]


def tidy(text: str) -> str:
    """A text of the model with a capital letter and a full stop. MedGemma often forgets the last one, which is no reason to reject it."""
    text = capital(" ".join(text.split()))
    return f"{text}." if text and (text[-1].isalnum() or text[-1] in ")%") else text


HARMLESS = set("""
    about after again also another approx around because been before being bring came come confirmed could daily days diagnosed does
    doing done each even evening ever every existing feel feeling felt from getting going good have here into just keep know known
    last left less like little lots made make many maybe mentioned mild months more morning most much need needed never notice
    noticed only other over past probably really related right same seems severe should side since some sometimes started still such
    take taken than that them then there these they thing things think this those time today usually very want week weekend weeks
    well went were what when where which while will with without would year years your
""".split())


def stems(text: str) -> set[str]:
    """The first five letters of the important words, so that "breath" and "breathing" are the same."""
    return {word[:5] for word in re.findall(r"[a-z]{4,}", text.lower()) if word not in HARMLESS}


# How a text says that something is not certain, and that one thing is the cause of another
UNCERTAIN = re.compile(
    r"\b(thinks?|thought|believes?|likely|probabl[ey]|possibl[ey]|possible|may|might|maybe|perhaps|could be|suspect\w*|seems?|appears?|assumes?|"
    r"(not|isn['’]t) (certain|sure)|unsure)\b",
    re.IGNORECASE,
)
CAUSE = re.compile(r"\b(caus(e|es|ed|ing)|because|due to|led to|leads? to|results? (of|from|in)|resulted (from|in)|(is|are|was|were|comes?|came) from)\b", re.IGNORECASE)
PROMISE = re.compile(r"\b(doctor|practice|clinic|they|we) (will|is going to|are going to) (tell|give|share|discuss|explain|inform|call|contact|let)\b", re.IGNORECASE)


# --- Words for professionals ---

# In an answer or a video, the model must say these in other words.
JARGON = re.compile(
    r"\b(systolic|bibasilar|bilateral(ly)?|o?edema|exacerbations?|diure\w+|leukocyt\w*|airspace disease|dietary indiscretions?|dyspnea|erythema|prurit\w+|"
    r"rhinorrhea|myocardial infarction)\b|\d ?/ ?6\b|\b[1-4]\+",
    re.IGNORECASE,
)
# What to say instead, for every patient. Without this, the model tries the same word three times.
SIMPLER = {"systolic": "a heart murmur", "bibasilar": "in the lower part of both lungs", "bilateral": "on both sides", "edema": "swelling from fluid",
           "oedema": "swelling from fluid", "exacerbation": "a sudden worsening", "diure": "medicine that removes extra water", "leukocyt": "white blood cells",
           "airspace": "a problem in the air sacs of the lungs", "dietary": "what you have been eating", "dyspnea": "shortness of breath",
           "erythema": "redness", "prurit": "itching", "rhinorrhea": "a runny nose", "myocardial": "a heart attack"}  # fmt: skip
ILLNESS = (
    r"(?:(?:congestive|chronic|rheumatoid|ulcerative|multiple|allergic|atopic|low|lower) )*(?:heart failure|chf|copd|asthma|eczema|sclerosis|gout|lupus|"
    r"(?:back|neck|knee|hip|shoulder|joint) pain|[a-z]+itis)"
)
WORSENING = re.compile(
    rf"\b(?:(?P<start>an?|the|this|your) )?(?:acute (?:on chronic )?)?(?:(?P<what>{ILLNESS}) exacerbations?|exacerbations? of(?: (?P<your>your))?|(?P<alone>exacerbations?))\b",
    re.IGNORECASE,
)
# These fit into every sentence, so the program replaces them itself. The longer ones come first.
REPLACE = tuple((re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE), simple) for pattern, simple in (
    (r"pulmonary o?edema", "fluid in the lungs"),
    (r"(?:pitting |peripheral )?o?edema", "swelling from fluid"),
    (r"no evidence of", "no sign of"),
    (r"(?:an |any )?airspace disease", "a problem in the air sacs of the lungs"),
    (r"(?:some of )?(?:the |your |a )?dietary indiscretions?", "what you have been eating"),
    (r"dyspnea on exertion", "shortness of breath when you are active"),
    (r"dyspnea", "shortness of breath"),
    (r"erythema", "redness"),
    (r"pruritus", "itching"),
    (r"rhinorrhea", "runny nose"),
    (r"myocardial infarction", "heart attack"),
))  # fmt: skip


def hard_word(text: str) -> str | None:
    """Which word patients do not understand, with a proposal, or None."""
    if not (found := JARGON.search(text)):
        return None
    simpler = next((words for start, words in SIMPLER.items() if found.group().lower().startswith(start)), "")
    return f'says "{found.group()}", which patients do not understand.' + (f' Say "{simpler}" instead' if simpler else " Use everyday words")


def simple_words(text: str) -> str:
    """The same text with simpler words: "an acute heart failure exacerbation" becomes "a sudden worsening of heart failure"."""

    def worsening(match: re.Match) -> str:
        start = (match["start"] or "").lower()
        new = {"the": "the sudden worsening", "this": "this sudden worsening", "your": "the sudden worsening"}.get(start, "a sudden worsening")
        if match["alone"]:
            new = f"{start} sudden worsening" if start in ("the", "this", "your") else "a sudden worsening" if start else "sudden worsening"
        else:
            new += " of" + (" your" if start == "your" or match["your"] else "") + (f" {match['what']}" if match["what"] else "")
        return capital(new) if match[0][0].isupper() else new

    text = WORSENING.sub(worsening, text)
    for pattern, simple in REPLACE:
        text = pattern.sub(lambda match: capital(simple) if match[0][0].isupper() else simple, text)
    return text


# --- Parts of a fact ---


def pieces(fact: str, is_name: bool) -> list[str]:
    """The parts of a fact, with the commas and brackets between them. A name is only cut at its brackets."""
    return re.findall(r"\([^()]*\)|[^()]+" if is_name else r"\([^()]*\)|[^,;()]+|[,;()]", fact)


def join_pieces(parts: list[str], wrong: set[int]) -> str:
    """The fact without its wrong parts. A bracket belongs to the words before it, so it goes with them."""
    kept, removed = [], False
    for n, part in enumerate(parts):
        removed = n in wrong or (removed and part[0] == "(")
        if not removed:
            kept.append(part)
    text = re.sub(r"\s+", " ", "".join(kept))
    text = re.sub(r"\s*([,;])(?:\s*[,;])+", r"\1", text)
    return re.sub(r"\s+([,;])", r"\1", text).strip(" ,;")


# Before a part of an explanation that the doctor only asked about and the patient answered, see check_excel.py
TOLD = "told by the patient: "


# The usual signs of a complete sentence, see fragment()
VERB = re.compile(
    r"\b(you|your|please|it|is|are|was|were|be|has|have|had|can|will|may|did|does|do|means?|shows?|showed|helps?|helped|continues?|looks?|looked|"
    r"stays?|needs?|makes?|gets?|takes?|comes?|lowers?|thinks?|said|says|found|ruled|affects?)\b|\w['’](s|re|ll|ve|t)\b",
    re.IGNORECASE,
)
EMERGENCY_WORDS = re.compile(r"\b112\b|one one two|emergency|ambulance", re.IGNORECASE)


# --- Excel ---


def note(name: str, lines: list[str]) -> None:
    """Write one part of the report of this run, and put all parts together in report.txt."""
    folder = RESULTS / "report"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    parts = [file.read_text(encoding="utf-8").rstrip() for file in sorted(folder.glob("*.txt"))]
    (RESULTS / "report.txt").write_text("\n\n\n".join(parts) + "\n", encoding="utf-8")


def patient_id() -> str:
    """The only patient of this run, such as D2N093."""
    return json.loads((RESULTS / "patient.json").read_text(encoding="utf-8"))["patient"]


def load_rows(excel: Path, patient: str) -> tuple[dict, list[dict]]:
    """The patient's line of the sheet Patients, and all rows about the patient with an id such as "Lab 1".

    The conversations are American. For Germany, the emergency number 911 becomes 112 here; the Excel is not changed.
    """
    workbook = openpyxl.load_workbook(excel, read_only=True)
    person, rows = None, []
    for sheet in workbook.worksheets:
        lines = list(sheet.iter_rows(values_only=True))
        if not lines or lines[0][0] != "Conversation":
            continue
        header = lines[0]
        mine = [dict(zip(header, line)) for line in lines[1:] if line[0] == patient]
        if sheet.title == "Patients":
            person = mine[0] if mine else None
            continue
        for number, values in enumerate(mine, start=1):
            rows.append(
                {
                    "id": str(values.get("Row") or f"{sheet.title} {number}"),  # the checked Excel keeps the old numbers
                    "sheet": sheet.title,
                    "lines": str(values.get("Line no.") or ""),
                    "facts": {
                        name: re.sub(r"\b911\b", "112", str(value))
                        for name, value in values.items()
                        if name and name not in SKIPPED_COLUMNS and value
                    },
                }
            )
    if person is None:
        sys.exit(f"Error: {patient} is not in the sheet Patients of {excel.name}")
    person = {name: "" if value is None else value for name, value in person.items()}
    return person, rows


def visit_row(person: dict) -> dict:
    """Why the patient came, in the same form as the other rows."""
    names = ("Patient", "Age", "Sex", "Reason for visit")
    return {"id": "Visit 1", "sheet": "Visit", "lines": "", "facts": {name: str(person[name]) for name in names if person.get(name)}}


def describe(rows: list[dict]) -> str:
    """The rows as text for the model."""
    return "\n".join(
        f"[{row['id']}] " + "; ".join(f"{k}: {to_you(v)}" for k, v in row["facts"].items())
        for row in rows
    )


def load_prepared(patient: str) -> list[dict]:
    """Nothing is prepared for a patient in these pipelines: the model writes every answer."""
    return []


def load_words() -> list[dict]:
    """The medical words of this patient's record, explained in general by the model, see make_words.py."""
    return json.loads(WORDS.read_text(encoding="utf-8"))["words"] if WORDS.exists() else []


VERBS = {"has": "have", "is": "are", "was": "were", "does": "do", "watches": "watch"}
# The patient as a third person. "Your doctor" and "people" are fine, and so is "Please be patient".
THIRD_PERSON = re.compile(r"\b(the|this|that|our|a) patient\b|\bpatient['’]s\b|\bthe patients?\b", re.IGNORECASE)


def to_you(text: str) -> str:
    """"The patient uses a pump" becomes "You use a pump", because the patient is the one who reads it."""

    def verb(match: re.Match) -> str:
        word = match[3]
        return f"{'You' if match[1][0].isupper() else 'you'} {match[2] or ''}{VERBS.get(word.lower()) or word[:-1]}"

    text = re.sub(r"\b(?:the )?patient['’]s\b", lambda m: "Your" if m[0][0].isupper() else "your", text, flags=re.IGNORECASE)
    text = re.sub(r"\b((?:the )?patient) ((?:already|also|still|never|only) )?(has|is|was|does|[a-z]{2,}[^s\W]s)\b", verb, text, flags=re.IGNORECASE)
    return re.sub(r"\bthe patient\b", lambda m: "You" if m[0][0] == "T" else "you", text, flags=re.IGNORECASE)


def third_person(text: str, rows: list[dict] = ()) -> str | None:
    """Where a text talks about the patient instead of to them, or None."""
    if found := THIRD_PERSON.search(text):
        return found.group()
    for row in rows:
        name = re.sub(r"\s*\(.*", "", row["facts"].get("Patient", "")).strip()
        if name and (found := re.search(rf"\b{re.escape(name)}(['’]s| (has|is|was|takes|uses|should|needs|feels|said|told|had|came|went))\b", text)):
            return found.group()
    return None


def friendly(text: str) -> str:
    """Excel words as people say them, without the remarks in brackets."""
    text = to_you(re.sub(r"\s*\([^)]*\)", "", text))
    text = re.sub(r"\bThe doctor\b", "Your doctor", text)
    for pattern, word in (
        (r"\bonce (daily|per day)\b", "once a day"),
        (r"\btwice (daily|per day)\b", "twice a day"),
        (r"\btimes (daily|per day)\b", "times a day"),
        (r"\bonce weekly\b", "once a week"),
        (r"^return visit to the (office|doctor)\b", "come back to see your doctor"),
        (r", then appointment for\b", " to make an appointment for"),
        (r"\bdaily\b", "every day"),
        (r"\bapprox\.", "about"),
        (r"(\d) ?mg\b", r"\1 milligrams"),
        (r"\bthe doctor\b", "your doctor"),
    ):
        text = re.sub(pattern, word, text, flags=re.IGNORECASE)
    return text.strip(" .")


def spoken_row(row: dict) -> str:
    """One row in fixed words, made without a model, so that nothing can be invented or mixed up."""

    def fact(name: str) -> str:
        value = row["facts"].get(name, "")
        return "" if value.startswith("not mentioned") else friendly(value)

    def join(*names: str) -> str:
        return ", ".join(value for value in map(fact, names) if value)

    sheet = row["sheet"]
    if sheet == "Medication":
        from avatar_medicines import spoken_medicine  # it needs this module

        return spoken_medicine(row)
    if sheet in ("Lab", "Imaging"):
        name = re.sub(r"\s*\(already done(?:, )?([^)]*)\)", lambda m: f". This was the result: {m[1]}" if m[1] else "", row["facts"]["What"])
        if row["facts"].get("Status") == "already done" or "already done" in row["facts"]["What"]:
            result = fact("Result")
            return f"This test was already done: {friendly(name)}.{' This was the result: ' + result + '.' if result and result not in name else ''}"
        when = fact("When")
        return f"This test is planned: {friendly(name)}{', ' + when if when else ''}."
    if sheet == "Warning Signs":
        return spoken_warnings([row])
    if sheet == "Diagnosis":
        name, status = fact("Name"), row["facts"].get("Confirmed / ruled out", "")
        if status.startswith("ruled out"):
            return f"Your doctor ruled this out: {name}."
        if status.startswith("suspected"):
            return f"Your doctor thinks that this is possible, but it's not certain: {name}."
        return f"Your doctor {'thinks that you have this' if status.startswith('the doctor thinks') else 'noted this'}: {name}."
    if sheet == "Unexplained Symptoms":
        symptom, next_step = fact("Symptom"), fact("Next steps")
        start = "Your doctor noticed this" if symptom.startswith("Finding: ") else "You told your doctor about this"
        after = f"The next step is this: {next_step}." if not unexplained(row) else "Your doctor didn't explain it, so please ask about it."
        return f"{start}: {symptom.removeprefix('Finding: ')}. {after}"
    if sheet == "Key messages":
        return f"This is an important point from your visit: {fact('Message')}."
    if sheet == "Side effects":
        from avatar_leaflets import spoken_leaflet  # it needs this module

        return spoken_leaflet(row)
    if sheet == "Not discussed":
        return (f"You told your doctor about this: {fact('Symptom that the patient told')}. Your doctor didn't talk about it. Please "
                "contact the practice soon, and call 112 if it's severe or gets worse.")  # fmt: skip
    start, names = {
        "Follow-up": ("This is planned next", ("What (appointment / referral)", "When")),
        "Action Taken": ("This was done at your visit", ("What",)),
        "Behavior & Aids": ("Your doctor asked you to do this", ("What", "How long")),
        "Visit": ("You went to the doctor because of this", ("Reason for visit",)),
    }[sheet]  # fmt: skip
    return f"{start}: {join(*names)}."


def unexplained(row: dict) -> bool:
    """A symptom without an explanation or a next step, so the patient should ask about it."""
    return row["sheet"] == "Unexplained Symptoms" and row["facts"].get("Next steps", "none").startswith(("none", "not mentioned"))


def open_points(rows: list[dict]) -> dict | None:
    """What the doctor didn't explain, so that the patient can ask. Like a prepared answer: the text is in fixed words, and the
    model normally writes its own one from the same rows."""
    points = [row for row in rows if unexplained(row) or row["sheet"] == "Not discussed"]
    if not points:
        return None
    urgent = [row for row in points if row["sheet"] == "Not discussed"]
    symptoms = [friendly(row["facts"]["Symptom"]).removeprefix("Finding: ") for row in points if row not in urgent]
    symptoms = [s[:1].lower() + s[1:] if s[1:2].islower() else s for s in symptoms]
    text = []
    if symptoms:
        text.append(f"Your doctor didn't explain this, so please ask about it: {'; '.join(symptoms)}.")
    text += map(spoken_row, urgent)
    return {
        "id": "ask_doctor",
        "question": ASK_DOCTOR,
        "rows": [row["id"] for row in points],
        "text": " ".join(text),
        "words": 80,
        "must": ["112"] if urgent else [],
        "include": "Every symptom in the rows, and to ask the doctor about it. If a row says to contact the practice and when to call 112, all of it.",
    }


NEXT_SIGN = re.compile(
    r"[,;]\s+(Any|New|More|Less|No|Not|Severe|Sudden|Persistent|Increas\w+|Decreas\w+|Wors\w+|Fever|Chills|Pain|Swelling|Shortness|Chest|Dizziness|Nausea|"
    r"Vomiting|Bleeding|Weight|Numbness|Weakness|Trouble|Difficulty|Problems?|Loss|Signs?|Symptoms?)\b"
)


def spoken_warnings(rows: list[dict]) -> str:
    """Each instruction once, followed by its signs. The urgent ones come last, in their own sentence."""
    signs: dict[str, list[str]] = {}
    for row in rows:
        # "Weight increasing, Any problems with breathing" are two signs
        symptom = NEXT_SIGN.sub(lambda match: f", or {match[1].lower()}", friendly(row["facts"]["Symptom"]))
        signs.setdefault(friendly(row["facts"].get("What to do", "Call the doctor")), []).append(symptom)
    signs = {re.sub(r"(\b112\b), (go to|or go to)\b", r"\1 or go to", todo): found for todo, found in signs.items()}
    ordered = sorted(signs.items(), key=lambda item: bool(EMERGENCY_WORDS.search(item[0])))
    return " ".join(f"Please {todo[:1].lower()}{todo[1:]} if you notice this: {', or '.join(s[:1].lower() + s[1:] for s in found)}." for todo, found in ordered)


# --- Model ---


class TooSlow(Exception):
    """The model did not answer before the time limit."""


UNTIL: ContextVar[float | None] = ContextVar("until", default=None)


@contextmanager
def time_limit(until: float):
    """All calls of ask_model() inside stop at this moment of time.monotonic(), with TooSlow."""
    token = UNTIL.set(until)
    try:
        yield
    finally:
        UNTIL.reset(token)


def ask_model(model: str, system: str, user: str, schema: dict, history: list[dict] = (), longest: int = 2048) -> dict | None:
    """The model's answer in the given JSON schema, or None if it is not usable. history: earlier messages.

    longest: in tokens, so that an answer that never ends stops early. The schema must have every field that the instructions
    name: otherwise the model tries to write a field that is not allowed, and does not end.
    """
    url = os.environ.get("LLAMA_URL", "http://127.0.0.1:8080")  # llama-server of llama.cpp, see scripts/model.sh
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            *history,
            {"role": "user", "content": user},
        ],
        "stream": False,
        "temperature": 0,
        "seed": 0,
        "max_tokens": longest,
        "cache_prompt": True,  # the instructions are the same every time, so they are only read once
        "chat_template_kwargs": {"enable_thinking": False},  # only Qwen3 has this switch
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
    }
    request = urllib.request.Request(
        f"{url}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    # The server is on this machine, so never go through a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    until = UNTIL.get()
    seconds = 600 if until is None else until - time.monotonic()
    if seconds <= 0:
        raise TooSlow
    try:
        with opener.open(request, timeout=seconds) as response:  # the answer comes in one piece, at the end
            reply = json.loads(response.read())
    except urllib.error.HTTPError as error:  # such as a question that is too long. Without an answer, the avatar declines.
        print(f"[model: error {error.code}] {error.read().decode(errors='replace')[:300]}", flush=True)
        return None
    except OSError as error:
        if until is not None and time.monotonic() >= until - 0.1:
            raise TooSlow from error
        raise
    try:
        choice = reply["choices"][0]
        return None if choice.get("finish_reason") == "length" else json.loads(choice["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def json_object(**properties) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
    }


def row_list(rows: list[dict]) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": [r["id"] for r in rows]}}


# --- Checks ---


def numbers(text: str) -> set[str]:
    """All numbers in a text. "one" is left out, because it is often not a number ("that one")."""
    words = re.findall(r"[a-z]+", text.lower())
    digits = re.findall(r"\d+(?:[.,]\d+)?", text.lower().replace("one one two", "112"))
    return {d.replace(",", ".") for d in digits} | {
        NUMBER_WORDS[w] for w in words if w in NUMBER_WORDS
    }


def fragment(text: str, rows: list[dict]) -> str | None:
    """The first sentence that is only copied from the Excel and has no verb, such as "No medication, no risk to self.", or None."""

    def plain(words: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", words.lower()))

    source = f" {plain(describe(rows))} "
    for sentence in re.split(r"(?<=[.?!])\s+", text.replace("[pause]", " ").strip()):
        if len(sentence.split()) > 1 and not VERB.search(sentence) and f" {plain(sentence)} " in source:
            return sentence
    return None


# More verbs, for sentences such as "Omeprazole reduces acid."
MORE_VERBS = re.compile(
    r"\b(am|do|don|must|should|could|would|may|might|let|call|take|keep|ask|use|go|get|weigh|eat|drink|avoid|stop|continue|check|measure|bring|rest|wear|"
    r"causes?|caused|removes?|reduces?|treats?|controls?|checks?|measures?|works?|keeps?|happens?|prevents?|increases?|relieves?|blocks?|contains?|"
    r"includes?|produces?|uses?|feels?|felt|came|went|got|gave|gives?|told|ordered|names?|planned|prescribed|noticed|confirmed|wants?|wanted|asked|started?|"
    r"stopped|allows?|brings?|carries|collects?|builds?|becomes?|became|affects?|examines?|examined|tests?|tells?|lets?|turns?|moves?|pumps?|breaks?|occurs?|see|sees)\b",
    re.IGNORECASE,
)
# A sentence that ends with one of these stops in the middle.
OPEN_END = re.compile(r"\b(and|or|but|because|the|a|an|of|which|your|if)[.!?]?$", re.IGNORECASE)


def incomplete(text: str) -> str | None:
    """Why a text is not made of complete sentences, or None. Every text for the patient must pass this."""
    text = " ".join(text.replace("[pause]", " ").split())
    if not text:
        return "there is no text"
    if text[-1] not in ".?!\"”":
        return f'the last sentence is not complete: "{text[-40:]}"'
    for sentence in re.split(r"(?<=[.?!])\s+(?=[A-Z0-9\"“])", text):
        plain_text = sentence.strip(" \"“”")
        if OPEN_END.search(plain_text) or not (VERB.search(plain_text) or MORE_VERBS.search(plain_text)):
            return f'"{sentence}" is not a complete sentence'
    return None


def certainty_problem(text: str, rows: list[dict]) -> str | None:
    """Where a text sounds more certain than the doctor, or None.

    A sentence that names a diagnosis which the doctor only thinks of must say so. If a row says "probably because of", the text must not
    say "because of". Sentences about taking a medicine are left out: "You take Lasix for heart failure" is about the medicine.
    """
    sentences = re.split(r"(?<=[.?!])\s+", text.replace("[pause]", " "))
    for row in rows:
        facts = row["facts"]
        whole = " ".join(facts.values())
        unsure = row["sheet"] == "Diagnosis" and facts.get("Confirmed / ruled out", "").startswith(("the doctor thinks", "suspected"))
        names = stems(re.sub(r"\([^()]*\)", "", facts.get("Name", ""))) if unsure else set()
        likely_cause = bool(CAUSE.search(whole) and UNCERTAIN.search(whole))
        for sentence in sentences:
            if UNCERTAIN.search(sentence):
                continue
            if names and 2 * len(names & stems(sentence)) >= len(names) and not re.search(r"\b(tak(e|es|ing)|medicines?|milligrams?|tablets?)\b", sentence, re.IGNORECASE):
                return f'"{sentence}" sounds certain, but the doctor only thinks so. Say "Your doctor thinks that ..." in this sentence'
            if likely_cause and CAUSE.search(sentence) and stems(sentence) & stems(whole):
                return f'"{sentence}" sounds certain, but the row says that it is only likely. Say "probably" or "Your doctor thinks that ..." in this sentence'
    return None


# "The date is not set yet, so please ask your doctor." Our own instructions want such sentences, but no row contains them. The program
# checks them itself: they are only true if the rows say "not mentioned". The second look of the model then gets the rest of the text.
NOT_SET = r"(?: (?:is|are|was|were|has|have))?(?: not|n['’]t)(?: been)?(?: yet)? (?:set|fixed|known|mentioned|decided|given|discussed|said)(?: yet)?"
NOT_SAID = r"your doctor (?:(?:didn['’]t|did not|hasn['’]t|has not)(?: yet)? (?:say|said|mention|mentioned|set|give|given|name|named))"
ABOUT = r"(?: (?:about|for) (?:it|this|that|them|the (?:exact )?(?:dates?|times?|timing|appointments?|details)))?(?: at your next visit)?"
ASK = rf"(?:please )?ask(?: your doctor| the practice)?(?:{ABOUT}| (?:when|how long)(?: [\w'’]+){{0,8}})"
ALSO_ASK = rf"(?:[,;]? (?:so |and |but )?{ASK})?"
OPEN_POINTS = {  # the column that must be "not mentioned", and the sentences
    "When": re.compile(
        rf"(?:(?:the |an? )?(?:exact )?(?:dates?|times?|timing)(?: (?:of|for)(?: [\w-]+){{1,6}}?)?{NOT_SET}|"
        rf"(?:no|there['’]s no|there is no) (?:exact )?(?:date|time)(?: (?:is|was|has been))?(?: (?:set|fixed|given))?(?: yet)?|"
        rf"{NOT_SAID} (?:when|(?:a|an|the) (?:exact )?(?:date|time)s?)(?: [\w'’]+){{0,8}}){ALSO_ASK}",
        re.IGNORECASE,
    ),
    "How long": re.compile(rf"(?:(?:the )?duration{NOT_SET}|(?:how long|for how long){NOT_SET}|{NOT_SAID} (?:for )?how long(?: [\w'’]+){{0,8}}){ALSO_ASK}", re.IGNORECASE),
}
NOT_EXPLAINED = re.compile(rf"your doctor (?:didn['’]t|did not) (?:explain|discuss) (?:this|it|these|them)(?: further)?{ALSO_ASK}", re.IGNORECASE)


def without_open_points(text: str, rows: list[dict]) -> str:
    """The text without the sentences that only say, correctly, that something is not set or not explained, and that the patient should ask."""

    def missing(column: str) -> bool:
        values = [row["facts"][column] for row in rows if column in row["facts"]]
        return bool(values) and all(value.startswith("not mentioned") for value in values)

    nothing_explained = bool(rows) and all(map(unexplained, rows))
    allowed = [pattern for column, pattern in OPEN_POINTS.items() if missing(column)] + ([NOT_EXPLAINED] if nothing_explained else [])
    if allowed:
        allowed.append(re.compile(ASK, re.IGNORECASE))
    sentences = re.split(r"(?<=[.?!])\s+", text.strip())
    return " ".join(s for s in sentences if not any(pattern.fullmatch(s.strip(" .!")) for pattern in allowed))


def find_problem(model: str, text: str, cited: list[dict], explanations: str = "", slide: str = "") -> str | None:
    """Why a text must not be spoken as it is, or None. First fixed rules, then a second look by the model.

    explanations: what medical words mean in general. The text may use it, although it is not in the rows.
    slide: the short words that a slide shows with the text. They are no sentences.
    """
    if not cited:
        return "no row"
    source = describe(cited)
    if found := certainty_problem(text, cited):
        return found
    if (found := PROMISE.search(text)) and not PROMISE.search(source):
        return f'"{found.group()}" promises something that is not in the rows'
    text = f"{text} {slide}".strip()
    if found := third_person(text, cited):
        return f'says "{found}", but the patient is the one who reads it: say "you"'
    invented = numbers(text) - numbers(source) - numbers(explanations)
    if "two" in text.lower() and "one one two" in text.lower():
        invented.discard("2")
    if invented:
        return f"number not in the rows: {', '.join(sorted(invented))}"
    if EMERGENCY_WORDS.search(text) and not EMERGENCY_WORDS.search(source):
        return "mentions an emergency, the rows do not"
    if EMERGENCY_WORDS.search(source) and not EMERGENCY_WORDS.search(text):
        return "leaves out the emergency instruction of the row"
    text = without_open_points(text, cited)
    if not text:  # only such sentences, and the program has checked them
        return None
    verdict = ask_model(
        model,
        (PROMPTS / "avatar_check.txt").read_text(encoding="utf-8").strip(),
        f"Rows:\n{source}" + (f"\n\nGeneral explanations:\n{explanations}" if explanations else "") + f"\n\nText:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(
            unsupported={"type": "string"},
            all_supported={"type": "boolean"},
        ),
    )
    if verdict is None or not verdict["all_supported"]:
        return f"second check: {(verdict or {}).get('unsupported') or 'no usable answer'}"
    return None

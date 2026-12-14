"""Step 5: write the text of the explainer video: video_text.json in the folder of the run.

Nothing is prepared for a patient. The order of the slides, the medicines with their doses, the warning signs, the urgent points
and the kind sentences are in fixed words or from a fixed list, the same for every patient. The model writes the rest, one slide
after the other, and only from the rows of the checked Excel. Every sentence must be complete. Each text is checked against its
rows. If it fails three times, the row is read out in fixed words. A text that is a bit long is only a warning in the report.
The last part repeats at most three key messages. If one of them says when to call, the complete warning signs are repeated instead.
Side effects of medicines and findings of the examination are not in the video; the patient can ask for them. The program replaces
words for professionals itself where it can ("exacerbation" becomes "sudden worsening"), and rejects the others.

Output: video_text.json for make_video.sh, and video_text.txt to check: each sentence with its rows.
A person with medical knowledge must check the text before a patient sees the video.
"""

import argparse
import json
import math
import re

from avatar_common import (
    EXCEL,
    NEXT_SIGN,
    PROMPTS,
    RESULTS,
    TOLD,
    ask_model,
    describe,
    find_problem,
    fragment,
    friendly,
    hard_word,
    incomplete,
    join_pieces,
    json_object,
    note,
    patient_id,
    pieces,
    row_list,
    simple_words,
    spoken_row,
    spoken_warnings,
    tidy,
    unexplained,
    visit_row,
    without_open_points,
)
from avatar_empathy import SENTENCES, feeling
from avatar_explain import difficult_words, prepared_word, sources_in, with_short
from avatar_medicines import combinations, short_name, spoken_medicine, value, with_combination
from avatar_sources import THINKS, load_visit

COMMON = set("your you're you'll doctor doctor's thinks there their about after again before because should would could please called might still".split())
TRIES = 3
LONG = 45  # words for one item. A longer one is only a warning in the report.
KEY_MESSAGES = 3  # at most, on one slide
POINTS, HEIGHT = 3, 720  # on one slide: points, and the height of their cards in pixels
TAGS = {"new": "NEW", "changed": "CHANGED", "continued": "CONTINUES", "discontinued": "STOPPED"}
# title, icon, colour, sheets
PARTS = [
    ("What your doctor found", "heart", "teal", ["Diagnosis"]),
    ("Your medicines", "pill", "blue", ["Medication"]),
    ("Your tests", "tube", "blue", ["Lab", "Imaging"]),
    ("What comes next", "calendar", "blue", ["Follow-up"]),
    ("At home", "house", "teal", ["Behavior & Aids"]),
    ("Please ask about", "person", "blue", ["Unexplained Symptoms"]),
]


# What the doctor only hears, sees or feels in the examination
EXAMINATION = re.compile(
    r"\b(crackles?|crepitations?|rales|rhonchi|murmurs?|bruits?|gallops?|jugular\w*|tender(ness)?|palpat\w+|auscultat\w+|range of motion|reflexes|guarding|"
    r"crepitus|lachman\w*|mcmurray\w*|phalen\w*|tinel\w*|straight leg raise|pitting|on (the |physical |your )?exam(ination)?|physical exam(ination)?)\b|\b[1-4] ?\+",
    re.IGNORECASE,
)
REFERRAL = re.compile(r"\b(refer|refers|referred|referring|referrals?)\b", re.IGNORECASE)
ARRANGED = re.compile(r"\byou(['’]ll| will|['’]re going to| are going to)\b", re.IGNORECASE)
# When to call, inside a key message
CALL = r"(?:call|contact|phone|notify|seek|go to the (?:emergency|hospital)|112)"
WHEN_TO_CALL = (
    re.compile(rf"(?:^|[;.])\s*(?:if|when|in case)\b[^;.]*\b{CALL}\b[^;.]*", re.IGNORECASE),
    re.compile(rf"(?:^|[;,.]\s*|\s+)(?:(?:and|or|then|but) )?(?:please )?\b{CALL}\b[^;.]*?\b(?:if|when|in case|for (?:any|new|more|severe|increas\w+|wors\w+))\b[^;.]*", re.IGNORECASE),
)


def for_video(row: dict) -> dict:
    """A diagnosis without what the doctor found in the examination and without what only the patient told. The patient can ask for it."""
    column = "Brief explanation"
    if row["sheet"] != "Diagnosis" or row["facts"].get(column, "not mentioned").startswith("not mentioned"):
        return row
    parts = pieces(row["facts"][column], False)
    wrong = {n for n, part in enumerate(parts) if EXAMINATION.search(part) or part.strip().lower().startswith(TOLD.strip())}
    return row | {"facts": row["facts"] | {column: join_pieces(parts, wrong) or "not mentioned"}} if wrong else row


def without_calls(row: dict) -> dict | None:
    """A key message without the part about when to call, because the recap repeats all warning signs. None if nothing else is left."""
    message = row["facts"].get("Message", "")
    if not any(pattern.search(message) for pattern in WHEN_TO_CALL):
        return row
    for pattern in WHEN_TO_CALL:
        message = pattern.sub("", message)
    message = " ".join(message.split()).strip(" ;,.")
    return row | {"facts": row["facts"] | {"Message": message}} if len(message.split()) > 1 else None


def kind(row: dict) -> int:
    """1: what the doctor found at this visit, 2: what was ruled out, 3: what the patient already had."""
    if "(pre-existing)" in row["facts"]["Name"] and row["id"] != "Diagnosis 1":
        return 3
    return 2 if row["facts"].get("Confirmed / ruled out", "").startswith("ruled out") else 1


def in_groups(title: str, rows: list[dict]) -> list[list[dict]]:
    """Each new diagnosis is written on its own, so that a kind sentence and the explanation follow it directly."""
    if title != "What your doctor found":
        return [rows] if rows else []
    groups_of = [[row] for row in rows if kind(row) == 1] + [[row for row in rows if kind(row) == number] for number in (2, 3)]
    return [group for group in groups_of if group]


def plain(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def position(text: str, phrase: str) -> int:
    """The place of a phrase in a text, counted in words, or -1. The same rule as in avatar_narration.py."""
    words, wanted = [plain(w) for w in text.split()], [plain(w) for w in phrase.split()]
    return next((n for n in range(len(words) - len(wanted) + 1) if wanted and words[n : n + len(wanted)] == wanted), -1)


def short(text: str, words: int) -> str:
    cut = text.split()
    return text if len(cut) <= words else " ".join(cut[:words]).rstrip(",;:") + " ..."


def tag(rows: list[dict]) -> str | None:
    if len(rows) != 1:
        return None
    facts = rows[0]["facts"]
    if facts.get("Confirmed / ruled out", "").startswith("ruled out"):
        return "RULED OUT"
    if facts.get("Confirmed / ruled out", "").startswith((THINKS, "suspected")):  # the slide must not look more certain than the doctor
        return "LIKELY" if facts["Confirmed / ruled out"].startswith(THINKS) else "POSSIBLE"
    return TAGS.get(facts.get("New / changed / discontinued", ""))


def rule_problem(text: str, rows: list[dict]) -> str | None:
    """Mistakes that the second check of the model has missed before."""
    states = {row["facts"].get("Status") for row in rows}
    if states == {"planned, not done yet"} and re.search(r"\b(did|was done|were done|showed|found|had an?)\b", text):
        return "the test is only planned, so it has no result yet"
    if problem := hard_word(text):
        return problem
    names = " ".join(row["facts"].get("Name", "") for row in rows).lower()  # "heart murmur" can also be the diagnosis
    if any(row["sheet"] == "Diagnosis" for row in rows) and (found := EXAMINATION.search(text)) and found.group().lower() not in names:
        return f'"{found.group()}" is a finding of the examination. Leave it out'
    if any(REFERRAL.search(fact) for row in rows for fact in row["facts"].values()) and ARRANGED.search(text) and not REFERRAL.search(text):
        return 'the doctor only refers the patient, and nothing is arranged yet. Say "Your doctor is referring you to ..."'
    if not without_open_points(text, rows):
        return "it only says that something is not set or not explained. First say what the row is about"
    if re.search(r"didn't talk about|did not talk about", text):
        return "do not say that the doctor didn't talk about something"
    if problem := incomplete(text):
        return problem
    if found := fragment(text, rows):
        return f'"{found}" is not a complete sentence'
    if any(row["sheet"] == "Unexplained Symptoms" for row in rows) and not re.search(r"\bask\b", text):
        return "the doctor didn't explain this, so say that the patient should ask about it"
    return None


def new_words(text: str, rows: list[dict]) -> list[str]:
    """Words that are not in the rows, for the person who checks the text. Most of them are harmless."""
    known = {w[:5] for w in re.findall(r"[a-z]{4,}", describe(rows).lower())}
    return [w for w in dict.fromkeys(re.findall(r"[a-z]{5,}", text.lower())) if w[:5] not in known and w not in COMMON]


def medicine_items(rows: list[dict]) -> list[dict]:
    """In fixed words, so that every dose is said exactly."""
    together = combinations(rows)
    items = []
    for row in rows:
        dose = ", ".join(part for part in (value(row, "Dose"), value(row, "How often")) if part)
        long = value(row, "How long")
        detail = f"{dose}, for {long}" if dose and long[:1].isdigit() else dose
        text = simple_words(" ".join(part for part in (spoken_medicine(row), together.get(row["id"], "")) if part))
        if row["id"] in together:
            detail = f"{detail + '. ' if detail else ''}Not together with {together[row['id']].split(' and ')[1].split(' together')[0]}"
        elif not detail and "instructions for the medicine say" in text:
            detail = "see the instructions in the pack"
        items.append({"text": text, "rows": [row], "point": short(short_name(row), 8), "detail": short(detail, 14),
                      "at": " ".join(text.split()[:2]), "problem": "in fixed words"})  # fmt: skip
    return items


def in_fixed_words(row: dict) -> dict:
    text = simple_words(spoken_row(row))
    point = simple_words(friendly(next(iter(row["facts"].values()))))
    return {"text": text, "rows": [row], "point": short(point, 8), "detail": "", "at": " ".join(text.split()[:2]), "problem": "in fixed words"}


WARNINGS: list[str] = []  # for the report


def write_part(model: str, topic: str, rows: list[dict]) -> list[dict]:
    """The items of one slide or more. Every row is used: what the model leaves out is read out in fixed words."""
    by_id = {row["id"]: row for row in rows}
    good, rejected = [], ""
    for _ in range(TRIES):
        todo = [row for row in rows if not any(row in item["rows"] for item in good)]
        if not todo:
            break
        reply = ask_model(
            model,
            (PROMPTS / "avatar_video.txt").read_text(encoding="utf-8").strip() + rejected,
            f"Topic: {topic}\n\nRows:\n{describe(todo)}",
            json_object(
                items={
                    "type": "array",
                    "items": json_object(
                        text={"type": "string"}, rows=row_list(todo), point={"type": "string"}, detail={"type": "string"}, words={"type": "string"}
                    ),
                }
            ),
        )
        problems = []
        for item in (reply or {"items": []})["items"]:
            cited = [by_id[i] for i in dict.fromkeys(item["rows"])]
            text = tidy(re.sub(r"(\d) ?mg\b", r"\1 milligrams", item["text"]))
            text = simple_words(" ".join(dict.fromkeys(re.split(r"(?<=[.?!])\s+", text))))  # each sentence once, in simple words
            item |= {name: simple_words(item[name]) for name in ("point", "detail", "words")}
            if text and cited and all(map(unexplained, cited)) and not re.search(r"\bask\b", text):
                text += " Your doctor didn't explain this, so please ask about it."
            if not text or any(row in other["rows"] for other in good for row in cited):
                continue
            slide = f"{item['point'].strip()}. {item['detail'].strip()}"
            if len(text.split()) > 2 * LONG:
                problem = "far too long"
            else:
                problem = rule_problem(text, cited) or find_problem(model, text, cited, slide=slide)
            if problem:
                problems.append(f'"{text}": {problem}')
                print(f"  rejected: {text} ({problem})", flush=True)
                continue
            if len(text.split()) > LONG:
                WARNINGS.append(f"longer than planned ({len(text.split())} words): {text}")
            at = item["words"] if position(text, item["words"]) >= 0 else " ".join(text.split()[:2])
            detail = "" if re.search(r"not (yet )?(mentioned|discussed|stated|set)|\bask your doctor", item["detail"], re.IGNORECASE) else short(item["detail"].strip(), 14)
            good.append({"text": text, "rows": cited, "point": short(item["point"].strip(), 8), "detail": detail, "at": at, "problem": ""})
        rejected = "\n\nThese texts were rejected. Do not repeat their mistakes:\n" + "\n".join(problems) if problems else ""
    good += [in_fixed_words(row) for row in rows if not any(row in item["rows"] for item in good)]
    return sorted(good, key=lambda item: min(rows.index(row) for row in item["rows"]))


def height(item: dict) -> int:
    """About how high the card of a point is, see card() in avatar_slides.py."""
    lines = math.ceil((len(item["point"]) + (9 if item.get("tag") else 0)) / 34)
    return 90 + 66 * lines + 52 * math.ceil(len(item["detail"]) / 50)


def groups(items: list[dict]) -> list[list[dict]]:
    """The points that fit on one slide."""
    result = [[]]
    for item in items:
        if result[-1] and (len(result[-1]) == POINTS or sum(map(height, result[-1])) + height(item) > HEIGHT):
            result.append([])
        result[-1].append(item)
    return [group for group in result if group]


def make_slides(title: str, icon: str, color: str, items: list[dict]) -> list[dict]:
    """at is searched in the whole slide, so it has to be found at the right place."""
    slides = []
    for group in groups(items):
        say, points, spoken_words = [], [], 0
        for item in group:
            at = item["at"]
            before = " ".join(say)
            if position(f"{before} {item['text']}", at) != spoken_words + position(item["text"], at):
                # The same words came earlier on this slide, so take as many words as make it unique.
                words = item["text"].split()
                at = next(
                    (" ".join(words[:n]) for n in range(2, len(words) + 1) if position(f"{before} {item['text']}", " ".join(words[:n])) == spoken_words),
                    item["text"],
                )
            point = {"at": at, "text": item["point"][:1].upper() + item["point"][1:]}
            if item["detail"]:
                point["detail"] = item["detail"]
            if item.get("tag"):
                point["tag"] = item["tag"]
            points.append(point)
            whole = " ".join(part for part in (item["text"], item.get("after", "")) if part)
            say.append(whole)
            spoken_words += len(whole.replace("[pause]", "").split())
        slide = {"title": title, "icon": icon, "color": color, "say": " ".join(say), "points": points}
        if any(item.get("gentle") for item in group):
            slide["tone"] = "gentle"
        slides.append(slide)
    return slides


def add_kind_sentence(model: str, items: list[dict]) -> None:
    """After the most difficult diagnosis. Only one, because repeated comfort sounds false."""
    found = [feeling(model, "What did the doctor find?", {"type": "record", "text": item["text"]}, item["rows"]) for item in items]
    for situation in ("serious", "suspected", "long_term"):
        for item, kind in zip(items, found):
            if kind and kind[1] in SENTENCES[situation]:
                item["after"] = f"{kind[1]} [pause] {item['after']}".strip()
                item["gentle"] = True
                return


def warning_slide(rows: list[dict], medicines: list[dict]) -> list[dict]:
    """In fixed words, because a model once gave a symptom the instruction of another one."""
    items = [
        {"text": simple_words(with_combination(spoken_warnings([row]), medicines)), "rows": [row],
         "point": short(simple_words(NEXT_SIGN.sub(lambda match: f", or {match[1].lower()}", friendly(row["facts"]["Symptom"]))), 12),
         "detail": friendly(row["facts"].get("What to do", "Call the doctor")), "at": "if you notice this", "problem": "", "tag": None}
        for row in rows
    ]  # fmt: skip
    for item in items:
        if re.search(r"\b112\b|emergency", item["detail"], re.IGNORECASE):
            item["tag"] = "URGENT"
    return make_slides("When to get help", "alert", "red", sorted(items, key=lambda item: item["tag"] == "URGENT"))


def write_video(model: str, patient: str) -> tuple[dict, str]:
    person, rows, review = load_visit(model, EXCEL, patient)
    name = re.sub(r"\s*\(.*", "", str(person["Patient"]))
    hello = f"Hello {name}, it's good to see you." if name and not name.startswith("not mentioned") else "Hello, it's good to see you."
    check, slides, told = [], [], set()

    visit = write_part(model, "Why the patient came", [visit_row(person)])
    check += visit
    start = make_slides("Your visit", "person", "teal", visit)
    start[0]["say"] = f"{hello} {start[0]['say']}"
    start[-1]["say"] += " Let's go through what your doctor found, and what happens next."
    slides += start

    written = {}
    for title, icon, color, sheets in PARTS:
        mine = [row for row in rows if row["sheet"] in sheets and (row["sheet"] != "Unexplained Symptoms" or unexplained(row))]
        mine = [for_video(row) for row in mine]
        items = medicine_items(mine) if title == "Your medicines" else [item for group in in_groups(title, mine) for item in write_part(model, title, group)]
        for item in items:
            item["tag"] = tag(item["rows"])
            item["after"] = with_short({"text": item["text"]}, told)["text"].removeprefix(item["text"]).strip()
        if title == "What your doctor found":
            add_kind_sentence(model, items)
        if title == "At home" and items:
            items[-1]["after"] += " If it isn't clear to you when or how to do this, please ask your doctor."
        if title == "Please ask about":
            items += [
                {"text": spoken_row(row), "rows": [row], "point": friendly(row["facts"]["Symptom that the patient told"]), "problem": "",
                 "detail": "contact the practice soon. If it's severe, or gets worse, call 112", "at": "contact the practice"}
                for row in rows if row["sheet"] == "Not discussed"
            ]  # fmt: skip
        written[title] = items
        check += items
        slides += make_slides(title, icon, color, items)

    warnings = [row for row in rows if row["sheet"] == "Warning Signs"]
    slides += warning_slide(warnings, rows)
    check += [{"text": simple_words(spoken_warnings([row])), "rows": [row], "problem": "in fixed words"} for row in warnings]

    # At the end, the key messages that MedGemma found in the conversation, see check_excel.py.
    # With warning signs, a key message does not say when to call: it is often only a part of them. All of them follow in fixed words.
    keys, all_signs = [row for row in rows if row["sheet"] == "Key messages"], ""
    if warnings:
        shorter = [without_calls(row) for row in keys]
        if any(new is None or new["facts"] != old["facts"] for old, new in zip(keys, shorter)):
            all_signs = f"And this is when to get help. {simple_words(with_combination(spoken_warnings(warnings), rows))}"
            WARNINGS.extend(f"key message without its part about when to call, because all warning signs follow: {old['facts'].get('Message', '')}"
                            for old, new in zip(keys, shorter) if new != old)  # fmt: skip
        keys = [row for row in shorter if row]
    keys = keys[:KEY_MESSAGES]
    key_items = [item | {"detail": "", "tag": None} for item in write_part(model, "The most important points to remember", keys)] if keys else []
    check += key_items

    # Without key messages, said again in the same, checked words: the first new or changed medicine, and the first thing to do at home.
    medicines = []
    for item in written["Your medicines"]:
        dose, often, long = (value(item["rows"][0], column) for column in ("Dose", "How often", "How long"))
        if item["tag"] in ("NEW", "CHANGED") and dose and often:
            how = ", ".join(part for part in (dose, often, ("for " if long[:1].isdigit() else "") + long) if part)
            medicines.append(item | {"text": f"Take {item['point']}: {how}.", "at": f"Take {item['point']}"})
    again = medicines[:1] + written["At home"][:1] + written["What comes next"][:1]
    if key_items:
        recap = make_slides("Most important", "check", "teal", key_items)[:1]
        recap[0]["say"] = f"So, here is the most important part again. {recap[0]['say']}"
        if warnings:
            recap[0]["say"] += f" {all_signs or 'And please get help if you notice one of the warning signs from this video.'}"
        slides += recap
    elif again:
        again = [{key: value for key, value in item.items() if key not in ("after", "tag")} for item in again]
        if warnings:
            again = again[:2] + [{"text": "And please get help if you notice one of the warning signs from this video.", "rows": warnings,
                                  "point": "Know when to get help", "detail": "", "at": "get help"}]  # fmt: skip
        recap = make_slides("Most important", "check", "teal", again)
        recap[0]["say"] = f"So, here is the most important part again. {recap[0]['say']}"
        slides += recap
    who = f", {name}" if hello.startswith(f"Hello {name},") else ""
    names = list(dict.fromkeys(link["name"] for link in sources_in(" ".join(slide["say"] for slide in slides))))
    sources = [{"at": "summary of your visit", "text": "Medical words were explained with", "detail": " and ".join(names)}] if names else []
    slides.append({
        "title": "Any questions?", "icon": "check", "color": "teal",
        "say": f"That was the summary of your visit{who}. It's not medical advice, so if you have any questions, please ask your doctor. Take care.",
        "points": [*sources, {"at": "any questions", "text": "Please ask your doctor", "detail": "This video is a summary of your visit, not medical advice."}],
    })  # fmt: skip
    for slide in slides:
        slide["say"] = " ".join(slide["say"].split()).removesuffix(" [pause]")
        for point in slide["points"]:
            assert position(slide["say"].replace("[pause]", ""), point["at"]) >= 0, (slide["title"], point["at"])

    said = " ".join(slide["say"] for slide in slides)
    unknown = [w for slide in slides for w in difficult_words(model, slide["say"]) if prepared_word(w) is None]
    lines = [f"{patient}, {person['Patient']}: {len(said.split())} words, about {len(said.split()) / 2.7:.0f} seconds", "NOT YET APPROVED by a person with medical knowledge", ""]
    for slide in slides:
        lines += [f"=== {slide['title']} ({slide.get('tone', 'normal')} voice)", slide["say"], ""]
    lines.append("From here on, nothing is shown or spoken. It is only for checking the text.\n")
    lines.append("=== Left out or doubtful: please compare with the conversation")
    lines += [f"- {line}" for line in review] or ["nothing"]
    used = {row["id"] for item in check for row in item["rows"]}
    missing = [row for row in rows if row["id"] not in used and row["sheet"] != "Action Taken"]
    parts = [item for item in check if item["problem"] == "in fixed words" and item["rows"][0]["sheet"] not in ("Medication", "Warning Signs", "Not discussed")]
    broken = list(dict.fromkeys(filter(None, (incomplete(slide["say"]) for slide in slides))))
    note("5b_video_text", [
        f"=== 5b. The text of the video, written by {model}: see video_text.txt",
        f"{len(slides)} slides, {len(said.split())} words. Medicines, doses and warning signs are always in fixed words.",
        "The model failed three times, so these rows are read out in fixed words:", *([f"- {item['text']}" for item in parts] or ["- none"]),
        "Texts that may have an incomplete sentence:", *([f"- {text}" for text in broken] or ["- none"]),
        "Not in the video:", *([f"- {describe([row])}" for row in missing] or ["- nothing"]),
        "Warnings, the texts are used:", *([f"- {text}" for text in WARNINGS] or ["- none"]),
    ])  # fmt: skip
    lines += ["", "=== Not in the video"] + ([f"- {describe([row])}" for row in missing] or ["nothing"])
    strange = [(item["text"], words) for item in check if not item["problem"] and (words := new_words(item["text"], item["rows"]))]
    lines += ["", "=== Words that are not in the Excel row: is the meaning still the same?"] + ([f"- {', '.join(w)}: {t}" for t, w in strange] or ["none"])
    lines += ["", "=== The rows behind the sentences"]
    for item in check:
        lines += [item["text"] + (f"   [{item['problem']}]" if item["problem"] else "")] + [f"    <- {describe([row])} (line {row['lines']})" for row in item["rows"]]
    lines += ["", f"Medical words that have no explanation: {', '.join(dict.fromkeys(unknown)) or 'none'}"]
    about = (
        f"The empathetic explainer video for {person['Patient']}, written by {model} with avatar_video_text.py. The voice "
        "has one tone and one speed, so it ignores [pause] and tone. NOT YET APPROVED by a person with medical knowledge."
    )
    return {"about": about, "slides": slides}, "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the text of the explainer video.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    video, check = write_video(args.model, patient_id())
    (RESULTS / "video_text.txt").write_text(check, encoding="utf-8")
    (RESULTS / "video_text.json").write_text(json.dumps(video, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(check)


if __name__ == "__main__":
    main()

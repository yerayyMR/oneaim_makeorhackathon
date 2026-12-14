"""One kind sentence after the avatar told a patient about their own diagnosis, and the reply to worried questions.

The model only chooses: does the answer tell a diagnosis, which one, and is it serious, long-term or mild? The sentence
comes from a short list that fits every patient (prompts/avatar_feelings.json), so no comfort can be invented.
The Excel decides about two things: an illness that was ruled out gets no sentence, and one that is only suspected gets a
sentence about not knowing. Each diagnosis gets a sentence only once, until the page is loaded again.
"""

import json
import re

from avatar_common import MESSAGES, PROMPTS, ask_model, describe, json_object

SENTENCES: dict[str, list[str]] = {
    situation: sentences
    for situation, sentences in json.loads((PROMPTS / "avatar_feelings.json").read_text(encoding="utf-8")).items()
    if situation != "about"
}
ALL_SENTENCES = [sentence for sentences in SENTENCES.values() for sentence in sentences]
GENTLE_TEXTS = {*ALL_SENTENCES, MESSAGES["worry"]}  # spoken calmly and without a smile


def feeling(model: str, question: str, reply: dict, rows: list[dict]) -> tuple[str, str] | None:
    """The id of the diagnosis that the reply tells, and the sentence for it. None if no sentence fits."""
    if reply["type"] != "record":
        return None
    status = {
        row["id"]: row["facts"].get("Confirmed / ruled out", "").lower()
        for row in rows
        if row["sheet"] == "Diagnosis"
    }
    possible = [
        row
        for row in rows
        if row["id"] in status and "ruled out" not in status[row["id"]] and not row["facts"].get("Name", "").lower().startswith("status post")
    ]
    if not possible:
        return None
    chosen = ask_model(
        model,
        (PROMPTS / "avatar_feeling.txt").read_text(encoding="utf-8").strip(),
        f"Diagnoses:\n{describe(possible)}\n\nQuestion: {json.dumps(question, ensure_ascii=False)}\n"
        f"Answer: {json.dumps(reply['text'], ensure_ascii=False)}",
        json_object(
            tells_diagnosis={"type": "boolean"},
            row={"type": "string", "enum": [*(row["id"] for row in possible), "none"]},
            situation={"type": "string", "enum": ["serious", "long_term", "mild"]},
        ),
    )
    if chosen is None or not chosen["tells_diagnosis"] or chosen["row"] == "none" or chosen["situation"] == "mild":
        return None
    situation = chosen["situation"] if not status[chosen["row"]].startswith("suspected") else "suspected"
    # Always the same sentence for the same diagnosis, so that it can be recorded, but another one for the next diagnosis.
    number = int(re.search(r"\d+", chosen["row"]).group()) - 1
    return chosen["row"], SENTENCES[situation][number % len(SENTENCES[situation])]


def with_feeling(reply: dict, found: tuple[str, str] | None, told: set[str]) -> dict:
    """The reply with the sentence at the end, unless this diagnosis already had one. told: diagnoses that had one."""
    if found is None or found[0] in told:
        return reply
    told.add(found[0])
    return reply | {"text": f"{reply['text']} {found[1]}", "feeling": found[1], "why": f"{reply['why']}; feeling: {found[0]}"}


def split_feeling(text: str) -> tuple[str, str]:
    """The answer and the sentence at its end, which may be empty."""
    for sentence in ALL_SENTENCES:
        if text.endswith(f" {sentence}"):
            return text.removesuffix(f" {sentence}"), sentence
    return text, ""


def is_worry(model: str, question: str) -> bool:
    """Does the patient ask how bad their illness is, such as "How long will I live?"? Only after the emergency checks."""
    found = ask_model(
        model,
        (PROMPTS / "avatar_worry.txt").read_text(encoding="utf-8").strip(),
        f"Question:\n{json.dumps(question, ensure_ascii=False)}",
        json_object(worry={"type": "boolean"}),
    )
    return bool(found and found["worry"])

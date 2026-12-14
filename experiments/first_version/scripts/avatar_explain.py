"""Explain a medical word in simple words. This is general knowledge of the model, not from the record and not advice.

An explanation is checked by a second look of the model, and always ends with the suggestion to ask the doctor. The
words in web/words.json were explained by a person, so they need no model. The
links lead to the search of two public health websites, where patients can read more. The model never writes a link, so
no link can be invented; nothing is sent to these websites until the patient clicks.

To try it, with Ollama running: python scripts/avatar_explain.py "heart failure exacerbation"
"""

import argparse
import json
import re
from urllib.parse import quote

from avatar_common import EMERGENCY_WORDS, MESSAGES, PROMPTS, ask_model, json_object, load_words, numbers

WEBSITES = {
    "MedlinePlus (US National Library of Medicine)": "https://vsearch.nlm.nih.gov/vivisimo/cgi-bin/query-meta?v%3Aproject=medlineplus&v%3Asources=medlineplus-bundle&query=",
    "NHS (health service of the United Kingdom)": "https://www.nhs.uk/search/results?q=",
}
MAX_TERM = 80  # letters
MAX_WORDS = 60
QUESTION = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:"
    r"what(?:'s| is| are| does| do) (?:the meaning of |meant by )?|explain (?:to me )?(?:what )?|define |"
    r"(?:i (?:don'?t|do not) (?:know|understand) )?what |i (?:don'?t|do not) (?:know|understand) (?:the word )?)"
    r"(?:an? |the )?[\"“']?(?P<term>[^?.!,;\"”]+?)[\"”']?(?: exactly)?(?: is| are| means?| stands? for)?(?: please)?\s*[?.!]*",
    re.IGNORECASE,
)
# With one of these, it is a question about the record or a question for advice, not about a word.
NOT_A_WORD = re.compile(
    r"\b(my|your|his|her|our|their|me|i|you|he|she|we|it|this|that|if|for|should|can|when|how|did|side effects?|doses?|"
    r"dosage|normal|maximum|best|safe|dangerous|risks?|results?|new|next|today|tomorrow|weather|time|name|number|address|"
    r"doctor|said|say|do|happens?|happened|wrong|chances?|alternatives?|difference)\b",
    re.IGNORECASE,
)
ADVICE = re.compile(r"\b(you should|you must|you need to|you have|your (?:illness|condition|heart|doctor)|\d+ ?mg)\b", re.IGNORECASE)


def asked_word(question: str) -> str | None:
    """The word in a question such as "What is heart failure?", or None for all other questions."""
    match = QUESTION.fullmatch(question.strip())
    if match is None:
        return None
    term = match["term"].strip()
    return None if NOT_A_WORD.search(term) or not 1 <= len(term.split()) <= 5 else term


def complete(explanation: str) -> str:
    """As the patient hears it, always with the suggestion to ask the doctor."""
    return f"{explanation} {MESSAGES['explain_after']}"


def explained(term: str, topic: str, explanation: str, why: str) -> dict:
    return {
        "type": "explained",
        "text": complete(explanation),
        "rows": [],
        "links": [{"name": name, "topic": topic, "url": url + quote(topic)} for name, url in WEBSITES.items()],
        "why": f"{why}: {term}",
    }


def prepared_word(term: str) -> dict | None:
    """The explanation that a person wrote for this word, or None."""
    term = " ".join(term.split())
    for word in load_words():
        if term.lower() in (name.lower() for name in word["names"]):
            return explained(term, word["names"][0], word["text"], "prepared word")
    return None


def with_short(reply: dict, told: set[str]) -> dict:
    """Add the prepared short explanation of one medical word, unless the patient already got it. told: what they got.

    Only for texts in fixed words. The model explains the word inside its answer, see compose() in avatar_answer.py.
    """
    for word in load_words():
        if word.get("short") and word["short"] not in told:
            if re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, word["names"])) + r")(?!\w)", reply["text"], re.IGNORECASE):
                told.add(word["short"])
                return reply | {"text": f"{reply['text']} {word['short']}"}
    return reply


def explanations_for(text: str, told: set[str]) -> dict[str, str]:
    """The short explanations of a person for the medical words in a text, without those that the patient already got."""
    return {
        word["names"][0]: word["short"]
        for word in load_words()
        if word.get("short") and word["short"] not in told
        and re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, word["names"])) + r")(?!\w)", text, re.IGNORECASE)
    }  # fmt: skip


def prepared_words_in(text: str) -> list[str]:
    """The parts of a text that have a prepared explanation, found without a model."""
    names = sorted((name for word in load_words() for name in word["names"]), key=len, reverse=True)
    found = re.findall(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", text, re.IGNORECASE)
    return list(dict.fromkeys(found))[:5]


def explain(model: str, term: str, prepared: bool = True) -> dict:
    """type "explained" with the text and the links, or type "unknown_word". prepared: use web/words.json if it has the word."""
    term = " ".join(term.split())[:MAX_TERM]
    unknown = {"type": "unknown_word", "text": MESSAGES["unknown_word"], "rows": [], "links": [], "why": f"no explanation: {term}"}
    if not term:
        return unknown
    if prepared and (found := prepared_word(term)):
        return found
    rejected = ""
    for _ in range(2):
        draft = ask_model(
            model,
            (PROMPTS / "avatar_explain.txt").read_text(encoding="utf-8").strip() + rejected,
            f"Term:\n{json.dumps(term, ensure_ascii=False)}",
            json_object(known={"type": "boolean"}, topic={"type": "string"}, explanation={"type": "string"}),
        )
        if draft is None or not draft["known"] or not draft["explanation"].strip():
            return unknown
        text = draft["explanation"].strip()
        problem = find_mistake(model, term, text)
        if problem is None:
            topic = draft["topic"].strip()[:MAX_TERM] or term
            return explained(term, topic, text, "explained")
        rejected = f"\n\nYour last explanation was rejected, because: {problem} Write a better one."
    return unknown | {"why": f"explanation rejected: {problem}"}


def find_mistake(model: str, term: str, text: str) -> str | None:
    if len(text.split()) > MAX_WORDS:
        return "It is too long."
    if advice := ADVICE.search(text):
        return f'It says "{advice.group()}".'
    verdict = ask_model(
        model,
        (PROMPTS / "avatar_explain_check.txt").read_text(encoding="utf-8").strip(),
        f"Term:\n{json.dumps(term, ensure_ascii=False)}\n\nExplanation:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(problem={"type": "string"}, good={"type": "boolean"}),
    )
    if verdict is None:
        return "The check gave no usable answer."
    return None if verdict["good"] else verdict["problem"] or "It is not good."


def difficult_words(model: str, text: str) -> list[str]:
    """The words of a text that the patient can click on."""
    found = ask_model(
        model,
        (PROMPTS / "avatar_words.txt").read_text(encoding="utf-8").strip(),
        f"Text:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(words={"type": "array", "items": {"type": "string"}}),
    )
    words = [word.strip() for word in (found or {"words": []})["words"]]
    return [w for w in dict.fromkeys(words) if 2 < len(w) <= MAX_TERM and w in text and not EMERGENCY_WORDS.search(w)][:5]


def simpler(model: str, text: str) -> dict:
    """Say an answer again in simpler words. If that does not work, explain its most difficult word instead."""
    after = f" {MESSAGES['explain_after']}"
    is_explanation = text.endswith(after)
    text = text.removesuffix(after)
    draft = ask_model(
        model,
        (PROMPTS / "avatar_simpler.txt").read_text(encoding="utf-8").strip(),
        f"Text:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(text={"type": "string"}),
    )
    new = (draft or {"text": ""})["text"].strip()
    problem = None
    if not new or new == text:
        problem = "nothing new"
    elif numbers(new) != numbers(text):
        problem = "other numbers"
    elif bool(EMERGENCY_WORDS.search(new)) != bool(EMERGENCY_WORDS.search(text)):
        problem = "other emergency instruction"
    else:
        verdict = ask_model(
            model,
            (PROMPTS / "avatar_simpler_check.txt").read_text(encoding="utf-8").strip(),
            f"Original:\n{json.dumps(text, ensure_ascii=False)}\n\nSimple version:\n{json.dumps(new, ensure_ascii=False)}",
            json_object(problem={"type": "string"}, good={"type": "boolean"}),
        )
        if verdict is None or not verdict["good"]:
            problem = (verdict or {}).get("problem") or "no usable check"
    if problem is None:
        return {"type": "simpler", "text": complete(new) if is_explanation else new, "rows": [], "links": [], "why": "said again in simpler words"}
    for word in difficult_words(model, text):
        found = explain(model, word)
        if found["type"] == "explained":
            return found | {"why": f"simpler version rejected ({problem}: {new}), {found['why']}"}
    return {"type": "not_simpler", "text": MESSAGES["not_simpler"], "rows": [], "links": [], "why": f"rejected ({problem}): {new}"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Explain medical words in simple words.")
    parser.add_argument("--model", default="qwen3:14b")
    parser.add_argument("terms", nargs="+")
    args = parser.parse_args()
    for term in args.terms:
        reply = explain(args.model, term)
        print(f"\n{term}\n{reply['text']}\n[{reply['why']}]", *(link["url"] for link in reply["links"]), sep="\n", flush=True)


if __name__ == "__main__":
    main()

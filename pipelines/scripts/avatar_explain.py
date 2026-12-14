"""Explain a medical word in simple words. This is general information, not from the record and not advice.

The explanation comes from the internet and always has its source, see avatar_internet.py: the model looks up the word on MedlinePlus or
Wikipedia, and only says in simpler words what stands there. A second look compares both texts. Without a page about the word, there
is no explanation, and the patient is told to ask the doctor. The link is the one of the page, so the model can't invent a link.
Only the name of the medical word is sent, never the question or anything about the patient.
The words of this patient's record are looked up once in advance, see make_words.py. All others are looked up when the patient asks.
"""

import json
import re

from avatar_common import EMERGENCY_WORDS, MESSAGES, PROMPTS, RESULTS, ask_model, capital, incomplete, json_object, load_words, numbers
from avatar_internet import pages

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


def explained(term: str, topic: str, explanation: str, why: str, source: dict) -> dict:
    """source: name and url of the website that the explanation comes from."""
    return {
        "type": "explained",
        "text": complete(explanation),
        "rows": [],
        "links": [link_to(source, topic)],
        "why": f"{why}: {term}, from {source['url']}",
    }


def link_to(source: dict, topic: str) -> dict:
    return {"name": source["name"], "topic": topic, "url": source["url"]}


def sources_in(text: str) -> list[dict]:
    """The links for the prepared explanations that a text uses as they are."""
    return [link_to(word["source"], word["names"][0]) for word in load_words() if word.get("short") and word["short"] in text]


def source_of(short: str | None) -> list[dict]:
    """The link for a short explanation that the model put into its answer in its own words."""
    return [link_to(word["source"], word["names"][0]) for word in load_words() if short and word.get("short") == short]


def prepared_word(term: str) -> dict | None:
    """The explanation that was already made for this word, or None."""
    term = " ".join(term.split())
    for word in load_words():
        if term.lower() in (name.lower() for name in word["names"]):
            return explained(term, word["names"][0], word["text"], "looked up in advance", word["source"])
    return None


def with_short(reply: dict, told: set[str]) -> dict:
    """Add the prepared short explanation of one medical word, unless the patient already got it. told: what they got.

    Only for texts in fixed words. The model explains the word inside its answer, see compose() in avatar_answer.py.
    """
    for word in load_words():
        if word.get("short") and word["short"] not in told:
            if re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, word["names"])) + r")(?!\w)", reply["text"], re.IGNORECASE):
                told.add(word["short"])
                links = [*reply.get("links", []), link_to(word["source"], word["names"][0])]
                return reply | {"text": f"{reply['text']} {word['short']}", "links": links}
    return reply


def explanations_for(text: str, told: set[str]) -> dict[str, str]:
    """The short explanations that were already made for the medical words in a text, without those that the patient already got."""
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
    """type "explained" with the text and its source, or type "unknown_word". prepared: use words.json of this run if it has the word."""
    term = " ".join(term.split())[:MAX_TERM]
    unknown = {"type": "unknown_word", "text": MESSAGES["unknown_word"], "rows": [], "links": [], "why": f"no explanation: {term}"}
    if not term:
        return unknown
    if prepared and (found := prepared_word(term)):
        return found
    word = ask_model(
        model,
        (PROMPTS / "avatar_topic.txt").read_text(encoding="utf-8").strip(),
        f"Term:\n{json.dumps(term, ensure_ascii=False)}",
        json_object(known={"type": "boolean"}, topics={"type": "array", "items": {"type": "string"}, "maxItems": 3}),
        longest=200,
    )
    if word is not None:  # never send the patient's name, whatever the model says
        word["topics"] = [topic for topic in word["topics"] if not patient_words() & set(re.findall(r"[a-z]+", topic.lower()))]
    if word is None or not word["known"] or not word["topics"]:
        return unknown | {"why": f"not a medical word: {term}"}
    why = "no website has a page about it"
    for page in pages(word["topics"]):
        rejected = ""
        for _ in range(2):
            draft = ask_model(
                model,
                (PROMPTS / "avatar_explain.txt").read_text(encoding="utf-8").strip() + rejected,
                f"Term:\n{json.dumps(term, ensure_ascii=False)}\n\nWebsite, page \"{page['title']}\":\n{page['text']}",
                json_object(fits={"type": "boolean"}, explanation={"type": "string"}),
                longest=400,
            )
            if draft is None or not draft["fits"] or not draft["explanation"].strip():
                why = f"{page['url']} is about something else"
                break
            text = capital(" ".join(draft["explanation"].split()))
            problem = find_mistake(model, term, text, page["text"])
            if problem is None:
                return explained(term, word["topics"][0], text, "looked up", page)
            why = f"rejected: {problem}"
            rejected = f"\n\nYour last explanation was rejected, because: {problem} Write a better one."
    return unknown | {"why": f"no explanation of {term}: {why}"}


def patient_words() -> set[str]:
    """The words of the patient's name."""
    file = RESULTS / "summary.json"
    name = json.loads(file.read_text(encoding="utf-8"))["patient"]["name"] if file.exists() else ""
    return {word for word in re.findall(r"[a-z]+", re.sub(r"\([^)]*\)", "", name.lower())) if len(word) > 2}


def find_mistake(model: str, term: str, text: str, page: str) -> str | None:
    if len(text.split()) > MAX_WORDS:
        return "It is too long."
    if problem := incomplete(text):
        return f"{problem}."
    if advice := ADVICE.search(text):
        return f'It says "{advice.group()}".'
    if invented := numbers(text) - numbers(f"{page} {term}"):
        return f"The website does not name this number: {', '.join(sorted(invented))}."
    verdict = ask_model(
        model,
        (PROMPTS / "avatar_explain_check.txt").read_text(encoding="utf-8").strip(),
        f"Term:\n{json.dumps(term, ensure_ascii=False)}\n\nWebsite:\n{page}\n\nExplanation:\n{json.dumps(text, ensure_ascii=False)}",
        json_object(problem={"type": "string"}, good={"type": "boolean"}),
        longest=300,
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
    new = capital((draft or {"text": ""})["text"].strip())
    problem = None
    if not new or new == text:
        problem = "nothing new"
    elif incomplete(new):
        problem = incomplete(new)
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


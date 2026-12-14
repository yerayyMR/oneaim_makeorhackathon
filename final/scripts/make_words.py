"""Step 4: explain the medical words of this patient's record, in general and in simple words, also in German and Spanish.

Nothing here was written by a person. The model chooses the difficult words, looks each one up on MedlinePlus or Wikipedia, and says in
simple words what stands there (avatar_explain.py). Every explanation keeps its source. A word without a page is left out, and the
website then says "please ask your doctor what this means".
The tabs, the video and the website use these words: words.json, and translations.json for the German and Spanish versions.
"""

import argparse
import json
import re

from avatar_common import EXCEL, WORDS, ask_model, friendly, json_object, note, patient_id
from avatar_explain import MAX_TERM, difficult_words, explain
from avatar_language import LANGUAGES, OWN, forget, from_english
from avatar_sources import load_visit

ALWAYS = {"Diagnosis": "Name", "Medication": "Name", "Lab": "What", "Imaging": "What"}  # these are always medical words
OTHERS = {"Follow-up": ("What (appointment / referral)", "With whom"), "Diagnosis": ("Brief explanation",), "Medication": ("What for",),
          "Behavior & Aids": ("What",), "Warning Signs": ("Symptom",), "Key messages": ("Message",)}  # fmt: skip
LONGEST_SHORT = 24  # words
MOST = 25


GETS_WORSE = re.compile(r"\b(exacerbations?|flare[- ]?ups?|flares?|worsening|decompensat\w+)\b", re.IGNORECASE)


def illness_in(name: str) -> str | None:
    """"Acute heart failure exacerbation" gives "heart failure". The video says "a sudden worsening of heart failure" and explains this word."""
    if not GETS_WORSE.search(name):
        return None
    left = re.sub(r"\b(acute|on chronic|of)\b", " ", GETS_WORSE.sub(" ", name), flags=re.IGNORECASE)
    return " ".join(left.split()) or None


def terms_of(model: str, rows: list[dict]) -> list[str]:
    """The words to explain, each once."""
    found = []
    for row in rows:
        if column := ALWAYS.get(row["sheet"]):
            name = friendly(row["facts"].get(column, "")).split(",")[0]
            found += [word for word in (illness_in(name) if row["sheet"] == "Diagnosis" else None, name) if word]
    for sheet, columns in OTHERS.items():
        text = ". ".join(friendly(row["facts"][c]) for row in rows if row["sheet"] == sheet for c in columns if row["facts"].get(c, "not mentioned") != "not mentioned")
        found += difficult_words(model, text) if text else []
    terms: dict[str, str] = {}
    for term in found:
        term = " ".join(re.sub(r"\b\d+ ?(milligrams?|mg|mcg|units?|percent)\b", "", term).split()).strip(" .")
        if 2 < len(term) <= MAX_TERM and len(term.split()) <= 6:
            terms.setdefault(term.lower(), term)
    return list(terms.values())[:MOST]


def word_of(term: str, reply: dict) -> dict:
    """The entry of words.json. short: one sentence that can follow an answer or be said in the video."""
    from avatar_common import MESSAGES

    text = reply["text"].removesuffix(MESSAGES["explain_after"]).strip()
    names = [term]
    topic = reply["links"][0]["topic"]
    if topic.lower() != term.lower() and topic.lower() in term.lower():  # "heart failure" in "congestive heart failure"
        names.append(topic)
    word = {"names": names, "text": text, "source": {"name": reply["links"][0]["name"], "url": reply["links"][0]["url"]}}
    first = re.split(r"(?<=[.?!])\s+", text)[0]
    if len(first.split()) <= LONGEST_SHORT and any(re.search(rf"\b{re.escape(name)}\b", first, re.IGNORECASE) for name in names):
        word["short"] = first
    return word


def names_in(model: str, names: list[str], settings: dict) -> list[str]:
    """How a word is called in another language."""
    found = ask_model(
        model,
        f"Translate medical words from English to {settings['name']}. Give the usual word that patients know, and up to two other usual names. "
        "Keep the names of medicines as they are called there. Only the words, without explanations. "
        f"Keep the whole meaning, for example a worsening. Use these words: {settings['glossary']}\nAnswer with JSON only.",
        f"Word: {json.dumps(names, ensure_ascii=False)}",
        json_object(names={"type": "array", "items": {"type": "string"}, "maxItems": 3}),
        longest=200,
    )
    return [name.strip() for name in dict.fromkeys((found or {"names": []})["names"]) if 2 < len(name.strip()) <= MAX_TERM]


def main() -> None:
    parser = argparse.ArgumentParser(description="Explain the medical words of the record.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    for file in (WORDS, OWN):
        file.unlink(missing_ok=True)
    _, rows, _ = load_visit(args.model, EXCEL, patient_id())
    words, failed, known = [], [], set()
    for term in terms_of(args.model, rows):
        reply = explain(args.model, term, prepared=False)
        print(f"{term}: {reply['text']}  [{reply['why']}]", flush=True)
        if reply["type"] != "explained":
            failed.append(reply["why"])
            continue
        word = word_of(term, reply)
        word["names"] = [name for name in word["names"] if name.lower() not in known]
        known |= {name.lower() for name in word["names"]}
        if word["names"]:
            words.append(word)

    translated = {"texts": [], "words": {}}
    for word in words:
        translated["words"][word["names"][0]] = {code: names_in(args.model, word["names"], s) or [word["names"][0]] for code, s in LANGUAGES.items()}
    save(WORDS, {"about": f"From the websites in 'source', in simpler words by {args.model}. NOT YET APPROVED by a person with medical knowledge.", "words": words})
    save(OWN, translated)  # first only the words, because the translation of the texts uses them
    forget()
    for word in words:
        for kind in ("text", "short"):
            if kind not in word:
                continue
            entry = {"id": f"word.{word['names'][0]}.{kind}", "en": word[kind]}
            for code in LANGUAGES:
                entry[code], problem = from_english(args.model, word[kind], code)
                if problem:
                    failed.append(f"{word['names'][0]}: no translation ({code}): {problem}")
            if all(entry.values()):
                translated["texts"].append(entry)
    save(OWN, translated)
    note("4_words", [
        "=== 4. Medical words, looked up on the internet and said in simpler words by the model: please check the meaning", "NOT YET APPROVED by a person with medical knowledge",
        *(f"- {' / '.join(word['names'])}: {word['text']}  [source: {word['source']['url']}]" for word in words), "", "Without an explanation or translation:", *([f"- {line}" for line in failed] or ["- nothing"]),
    ])  # fmt: skip
    print(f"{len(words)} words explained, {len(failed)} problems")


def save(file, data: dict) -> None:
    file.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

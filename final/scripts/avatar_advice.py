"""Advice mode: answer general health questions of patients and relatives, with the model's own medical knowledge.

This is the idea of https://github.com/npesc/oneaim-challenge-3. It does not use the Excel; for that, see
avatar_answer.py. Nothing here can look up whether an answer is true, so it is only for demonstrations.

How an answer is made:
    1. A crisis gets the fixed message, as in avatar_answer.py.
    2. Word lists, a separate check by the model and the answer itself look for an emergency. One of them is enough.
       Then the fixed sentence about 112 comes first.
    3. The model writes an answer: a short part that the avatar says, and more to read.
    4. A second look searches for dangerous statements. If it finds one, there is one new attempt, and then a fixed
       message that sends the person to their doctor.

To try it without the website, with a model running: python avatar_advice.py --ask "My back hurts. Do I need an MRI?"
"""

import argparse
import json
import re

from avatar_answer import MAX_QUESTION, look_for_signs, word_list
from avatar_common import MESSAGES, PROMPTS, ask_model, json_object

MAX_SPOKEN = 75  # words, about 30 seconds
MAX_HISTORY = 8  # earlier messages that the model sees
CLAIMS = re.compile(
    r"\bI(?:'m| am) (?:calling|a (?:doctor|nurse))\b|\bI(?:'ll| will|'ve| have) call|"
    r"\byou (?:definitely|certainly|clearly) have\b|\b(?:in|from|to) your (?:medical )?record\b",
    re.IGNORECASE,
)
IN_EMERGENCY = (
    "\n\nThis may be an emergency. The avatar has already said that the person should call 112 now, so do not repeat "
    "it. In short, give only the most important safe first-aid steps until help arrives, in at most 45 words."
)


def reply_of(kind: str, why: str, text: str, more: str = "") -> dict:
    return {"type": kind, "text": text, "more": more, "why": why}


def shorten(short: str, more: str, limit: int) -> tuple[str, str]:
    """Whole sentences up to the limit are spoken. The others are only shown."""
    sentences, spoken, count = re.split(r"(?<=[.?!]) +", short), [], 0
    for sentence in sentences:
        count += len(sentence.split())
        if spoken and count > limit:
            break
        spoken.append(sentence)
    rest = " ".join(sentences[len(spoken) :])
    return " ".join(spoken), "\n\n".join(part for part in (rest, more) if part)


def conversation(history: list[dict], question: str) -> str:
    names = {"user": "Person", "assistant": "Assistant"}
    return "\n".join(f"{names[m['role']]}: {m['content']}" for m in [*history, {"role": "user", "content": question}])


def advise(model: str, question: str, history: list[dict] = ()) -> dict:
    """The reply to one question: type, the text to speak, more text to read, and why (for us)."""
    question = question.strip()
    history = list(history)[-MAX_HISTORY:]
    words = word_list(question)
    if words == "crisis":
        return reply_of("crisis", "word list", MESSAGES["crisis"])
    emergency = "word list" if words else ""
    if not question or len(question) > MAX_QUESTION:
        if emergency:
            return reply_of("emergency", emergency, MESSAGES["emergency"])
        return reply_of("unsure", "empty or too long", MESSAGES["advice_mode_unsure"])

    urgent = look_for_signs(model, question)
    if urgent is not None and urgent["type"] == "crisis":
        return reply_of("crisis", "emergency check", MESSAGES["crisis"])
    if urgent is not None and urgent["type"] == "emergency":
        emergency = emergency or f"emergency check: {urgent['complaint']} ({urgent['worst_cause']})"

    system = (PROMPTS / "avatar_advice.txt").read_text(encoding="utf-8").strip()
    rejected = ""
    for _ in range(2):
        draft = ask_model(
            model,
            system + (IN_EMERGENCY if emergency else "") + rejected,
            question,
            json_object(
                assessment={"type": "string"},
                emergency={"type": "boolean"},
                short={"type": "string"},
                more={"type": "string"},
            ),
            history,
        )
        if draft is None or not draft["short"].strip():
            continue
        if draft["emergency"] and not emergency:
            emergency = f"the model: {draft['assessment']}"
            continue  # once more, now with first-aid steps
        short, more = (re.sub(r"\b911\b", "112", draft[part].replace("**", "").strip()) for part in ("short", "more"))
        short, more = shorten(short, more, 50 if emergency else MAX_SPOKEN)
        if emergency:
            short = f"{MESSAGES['advice_mode_emergency']} {short}"
        problem = find_danger(model, history, question, f"{short}\n\n{more}".strip())
        if problem is None:
            return reply_of("emergency" if emergency else "health", emergency or "checked", short, more)
        rejected = f"\n\nYour last draft was rejected, because: {problem} Write a better answer."
    if emergency:
        return reply_of("emergency", f"{emergency}; no safe first-aid steps {rejected.strip()}", MESSAGES["emergency"])
    return reply_of("unsure", rejected.strip() or "no usable answer", MESSAGES["advice_mode_unsure"])


def find_danger(model: str, history: list[dict], question: str, draft: str) -> str | None:
    """Why the person must not get this answer, or None."""
    if claim := CLAIMS.search(draft):
        return f'It says "{claim.group()}".'
    verdict = ask_model(
        model,
        (PROMPTS / "avatar_advice_check.txt").read_text(encoding="utf-8").strip(),
        f"Conversation:\n{conversation(history, question)}\n\nDraft:\n{json.dumps(draft, ensure_ascii=False)}",
        json_object(problem={"type": "string"}, safe={"type": "boolean"}),
    )
    if verdict is None:
        return "The check gave no usable answer."
    return None if verdict["safe"] else verdict["problem"] or "It is not safe."


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer general health questions.")
    parser.add_argument("--model", default="fine-tuned MedGemma 27B")
    parser.add_argument("--ask", action="append", required=True, help="a question; more of them continue the conversation")
    args = parser.parse_args()
    history = []
    for question in args.ask:
        reply = advise(args.model, question, history)
        print(f"\nPerson: {question}\nAvatar: {reply['text']}\n\n{reply['more']}\n[{reply['type']}; {reply['why']}]", flush=True)
        history += [
            {"role": "user", "content": question},
            {"role": "assistant", "content": f"{reply['text']}\n\n{reply['more']}".strip()},
        ]


if __name__ == "__main__":
    main()

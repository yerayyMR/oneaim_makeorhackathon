"""Write the spoken text of an explainer video for one patient, from the rows of the Excel file only.

Started through run_extraction.sh, which also starts the Ollama server. As a cluster job:
    MODEL=qwen3:14b TASK=avatar_script TASK_SCRIPT=avatar_script.py TIME=00:20:00 \
        bash scripts/submit_extraction.sh --patient D2N093

The model writes the text, and every sentence is checked against its rows. Warning signs are the exception: they are
read out in fixed words, because the model once gave a symptom the instruction of another one.

Output: runs/avatar/<patient>/script.json, with the Excel rows behind every sentence, and script.txt to read and check.
A person must check the text before the video is made.
"""

import argparse
import json
import sys
from pathlib import Path

from avatar_common import (
    EXCEL,
    MESSAGES,
    PROJECT,
    PROMPTS,
    ask_model,
    describe,
    find_problem,
    json_object,
    load_rows,
    row_list,
)


def warning_sentences(warnings: list[dict]) -> list[dict]:
    if not warnings:
        return []
    sentences = [{"text": "Your record also lists warning signs, and what to do.", "rows": [], "problem": None}]
    for row in warnings:
        facts = row["facts"]
        text = f"{facts['Symptom']}: {facts['What to do'][:1].lower()}{facts['What to do'][1:]}."
        sentences.append({"text": text, "rows": [row["id"]], "problem": None})
    return sentences


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the text of an explainer video.")
    parser.add_argument("--model", default="qwen3:14b")
    parser.add_argument("--patient", default="D2N093", help="conversation in the Excel")
    parser.add_argument("--excel", type=Path, default=EXCEL)
    args = parser.parse_args()

    person, rows = load_rows(args.excel, args.patient)
    warnings = [row for row in rows if row["sheet"] == "Warning Signs"]
    others = [row for row in rows if row["sheet"] != "Warning Signs"]
    by_id = {row["id"]: row for row in rows}

    reply = ask_model(
        args.model,
        (PROMPTS / "avatar_script.txt").read_text(encoding="utf-8").strip(),
        f"Reason for visit: {person['Reason for visit']}\n\nRows:\n{describe(others)}",
        json_object(
            sentences={
                "type": "array",
                "items": json_object(text={"type": "string"}, rows=row_list(others)),
            }
        ),
    )
    if reply is None:
        sys.exit("Error: no usable answer from the model")

    sentences = [
        {"text": f"Hello {person['Patient'].split(' (')[0]}. This is a summary of your visit.", "rows": [], "problem": None}
    ]
    for sentence in reply["sentences"]:
        cited = [by_id[i] for i in sentence["rows"]]
        problem = find_problem(args.model, sentence["text"], cited)
        sentences.append({**sentence, "problem": problem})
    sentences += warning_sentences(warnings)
    sentences.append({"text": MESSAGES["goodbye"], "rows": [], "problem": None})

    folder = PROJECT / "runs" / "avatar" / args.patient
    folder.mkdir(parents=True, exist_ok=True)
    result = {
        "patient": person["Patient"],
        "conversation": args.patient,
        "model": args.model,
        "sentences": sentences,
        "rows": rows,
    }
    (folder / "script.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    problems = sum(s["problem"] is not None for s in sentences)
    text = [f"{problems} sentences with a possible problem, marked with !!", ""]
    for sentence in sentences:
        text.append(sentence["text"])
        text.append(f"    <- {', '.join(sentence['rows']) or 'fixed text'}")
        if sentence["problem"]:
            text.append(f"    !! {sentence['problem']}")
    used = {row for sentence in sentences for row in sentence["rows"]}
    words = sum(len(s["text"].split()) for s in sentences)
    text += ["", f"{words} words", "Rows that are not mentioned:"]
    text += [f"  {row['id']}: {row['facts']}" for row in rows if row["id"] not in used]
    (folder / "script.txt").write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))


if __name__ == "__main__":
    main()

"""Step 1: from the conversation to the Excel, with the fine-tuned MedGemma. Both pipelines use this same step.

Uses conversation_to_excel.py, system_prompt.txt and schema.json exactly as the model was trained and tested. This program adds:
    - "(pre-existing)" after a diagnosis, if the doctor lists it as medical history. The other programs need this remark to keep
      old illnesses apart from new ones. It is a fixed rule, not the model, and the report shows where it was used.
    - conversation.json: the numbered lines, so that the later steps can check who said what.

Input: one conversation file. Nothing else about the patient is read.
Output, in the folder of the run: conversation.json, summary.xlsx, summary.json and a part of report.txt
"""

import argparse
import json
import re
import tempfile
from pathlib import Path

import conversation_to_excel as excel
import pandas as pd
from avatar_common import EXCEL, RESULTS, note
from avatar_sources import stems, with_patient

HISTORY = re.compile(r"\b(past medical history|medical history|(past|known|prior|previous) history|history (significant |notable )?(of|for)|known (to have|case of))\b", re.IGNORECASE)
FAMILY = re.compile(r"\b(family|mother|father|parents?|brother|sister|grand\w+) (medical )?history\b", re.IGNORECASE)
# A new or worse illness is not an old one, also if the patient had the same illness before.
NEWLY = re.compile(r"\b(acute|exacerbat\w*|worse\w*|flare\w*|new|recurren\w*|decompensat\w*)\b", re.IGNORECASE)
WORSE = re.compile(r"\b(exacerbat\w*|worse\w*|flare\w*|decompensat\w*)\b", re.IGNORECASE)
COLUMNS = {  # the same sheets and columns as in the Excel of the team
    "Patients": ["Conversation", "Patient", "Age", "Sex", "Reason for visit", "Full name in SIMORD", "Medication", "Lab", "Imaging",
                 "Follow-up", "Diagnosis", "Action Taken", "Behavior & Aids", "Warning Signs", "Unexplained Symptoms"],
    "Medication": ["Conversation", "Patient", "Name", "New / changed / discontinued", "Dose", "How often", "How long", "What for"],
    "Lab": ["Conversation", "Patient", "What", "When", "Why"],
    "Imaging": ["Conversation", "Patient", "What", "Why"],
    "Follow-up": ["Conversation", "Patient", "What (appointment / referral)", "When", "With whom"],
    "Diagnosis": ["Conversation", "Patient", "Name", "Confirmed / ruled out", "Brief explanation"],
    "Action Taken": ["Conversation", "Patient", "What"],
    "Behavior & Aids": ["Conversation", "Patient", "What", "How long"],
    "Warning Signs": ["Conversation", "Patient", "Symptom", "What to do"],
    "Unexplained Symptoms": ["Conversation", "Patient", "Symptom", "Since when", "Next steps", "When", "With whom"],
}  # fmt: skip


def empty_template(folder: Path) -> Path:
    """conversation_to_excel.py copies the names of the columns from an Excel. This one has only the names and no patients."""
    file = folder / "template.xlsx"
    with pd.ExcelWriter(file) as writer:
        pd.DataFrame(columns=["About this file", "A", "B", "C"]).to_excel(writer, sheet_name="Overview", index=False)
        for name, columns in COLUMNS.items():
            more = [] if name == "Patients" else ["Line no.", "Labeled in SIMORD?"]
            pd.DataFrame(columns=columns + more).to_excel(writer, sheet_name=name, index=False)
    return file


def mark_old(summary: dict, lines: list[dict]) -> list[str]:
    """Add "(pre-existing)" to the illnesses that the doctor lists as medical history. Returns what was changed."""
    changed = []
    for item in summary["diagnosis"]:
        if item["status"] == "ruled out" or "pre-existing" in item["name"].lower() or NEWLY.search(item["name"]) or WORSE.search(item["explanation"]):
            continue
        wanted = stems(item["name"])
        for line in lines:
            found = HISTORY.search(line["transcript"])
            if line["speaker"] == "DOCTOR" and found and wanted and not FAMILY.search(line["transcript"]):
                after = re.split(r"\bpresent(s|ing)\b|\bcomes? in\b|\bhere (today )?(for|with)\b", line["transcript"][found.end() :])[0]
                if wanted <= stems(after):
                    item["name"] = f"{item['name']} (pre-existing)"
                    changed.append(f"{item['name']}: the doctor lists it as medical history in line {line['turn_id']}")
                    break
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the Excel of one conversation with the fine-tuned MedGemma.")
    parser.add_argument("conversation", type=Path)
    parser.add_argument("--server", required=True, help="address of llama-server with MedGemma")
    args = parser.parse_args()

    conversation = excel.read_conversation(args.conversation)
    lines = [{"turn_id": number, "speaker": who, "transcript": text} for number, who, text in conversation["turns"]]
    patient = excel.short(conversation["id"])
    answer = excel.ask(args.server, conversation, 4000, 1800)
    (RESULTS / "medgemma_answer.txt").write_text(answer, encoding="utf-8")  # as it came from the model
    summary = excel.parse(answer, {line["turn_id"] for line in lines})
    if not any(summary[sheet] for sheet in excel.FIELDS):
        raise SystemExit(f"Error: MedGemma gave no usable answer, see {RESULTS / 'medgemma_answer.txt'}")
    changed = mark_old(summary, with_patient(lines))

    with tempfile.TemporaryDirectory() as folder:
        excel.TEMPLATE = empty_template(Path(folder))
        excel.write_excel({conversation["id"]: summary}, EXCEL)
    EXCEL.with_suffix(".json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / "conversation.json").write_text(
        json.dumps({"id": conversation["id"], "patient": patient, "lines": lines}, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    without = [f"{name}: {item[excel.MAIN[name]]}" for name in excel.FIELDS for item in summary[name] if not item["lines"]]
    note("1_excel", [
        f"=== 1. The Excel of {patient}, made from the conversation by {excel.MODEL_NAME}",
        "NOT YET APPROVED by a person with medical knowledge",
        ", ".join(f"{name}: {len(summary[name])}" for name in [*excel.FIELDS, "key_messages"]),
        "", "Marked as pre-existing by a fixed rule:", *([f"- {line}" for line in changed] or ["- nothing"]),
        "", "Without a line number, so please look for them in the conversation:", *([f"- {line}" for line in without] or ["- nothing"]),
    ])  # fmt: skip
    print(f"Excel of {patient}: {EXCEL}")


if __name__ == "__main__":
    main()

"""Doctor-patient conversation -> patient-summary Excel, with iaso's fine-tuned MedGemma 27B.

The model (https://huggingface.co/kandelaa13/Makeathon_chat_to_excel) runs in llama.cpp's llama-server. This script:
  1. reads each conversation and numbers its lines ("[12] DOCTOR: ...");
  2. sends it with the exact system prompt the model was trained with (system_prompt.txt) and forces the answer
     into the JSON structure of schema.json; greedy decoding, as in every score we report;
  3. checks the answer (only real line numbers, no empty or placeholder items, duplicates merged);
  4. writes one Excel in the layout of Doctor_Conversations_Train_all_63_EN.xlsx, plus a "Side effects" column and
     a "Key messages" sheet for the patient video; and the raw JSON next to it.

Usage:
    python conversation_to_excel/conversation_to_excel.py data/txt/test/001_primock57_1_5.txt -o summary.xlsx
    python conversation_to_excel/conversation_to_excel.py my_visit.txt other_visit.txt -o visits.xlsx

Input files: the repository's data/txt format ("    12  DOCTOR   text"), or plain text with one line per turn
("DOCTOR: text" / "PATIENT: text", "D:" / "P:" also work).
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent.parent / "Doctor_Conversations_Train_all_63_EN.xlsx"  # team format: sheets, columns, Overview
SYSTEM_PROMPT = (HERE / "system_prompt.txt").read_text(encoding="utf-8").strip()
SCHEMA = json.loads((HERE / "schema.json").read_text(encoding="utf-8"))
MODEL_NAME = "iaso MedGemma 27B fine-tuned (ft-e4, 100 conversations, Q4_K_M)"

PATIENT_FIELDS = ["name", "age", "sex", "reason_for_visit"]
FIELDS = {
    "medication": ["name", "status", "dose", "frequency", "duration", "reason", "side_effects"],
    "lab": ["name", "status", "when", "reason"],
    "imaging": ["name", "status", "reason"],
    "followup": ["what", "when", "with_whom"],
    "diagnosis": ["name", "status", "explanation"],
    "action_taken": ["what"],
    "behavior": ["what", "duration"],
    "warning_signs": ["symptom", "what_to_do"],
    "unexplained_symptoms": ["symptom", "since_when", "next_steps"],
}
MAIN = {cat: fields[0] for cat, fields in FIELDS.items()}
PLACEHOLDER = re.compile(
    r"^\s*(not (mentioned|stated|specified|discussed|given|applicable)|none( mentioned| stated| given)?|n/?a|"
    r"unknown|unspecified|no plan|-+)\s*\.?\s*$", re.I)
NM = "not mentioned"


# ------------------------------------------------------------------ 1. read and number the conversation
NUMBERED = re.compile(r"^>?\s*(\d+)\s+(DOCTOR|PATIENT|\S+)\s+(.*)$")
PLAIN = re.compile(r"^\s*(DOCTOR|PATIENT|DR|DOC|D|P|PT)\s*[:\-]\s*(.*)$", re.I)
SPEAKER = {"D": "DOCTOR", "DR": "DOCTOR", "DOC": "DOCTOR", "P": "PATIENT", "PT": "PATIENT"}


def read_conversation(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    m = re.search(r"\(([^)]+)\)\s*$", lines[0]) if lines else None
    cid = m.group(1) if m else path.stem  # data/txt files name the conversation in their first line
    turns = []
    for line in lines[1:] if m else lines:
        if line.startswith("Reference orders"):  # train/dev footer with the reference labels: never sent
            break
        n, p = NUMBERED.match(line), PLAIN.match(line)
        if n:
            turns.append((int(n.group(1)), n.group(2).upper(), n.group(3).strip()))
        elif p:
            turns.append((len(turns) + 1, SPEAKER.get(p.group(1).upper(), p.group(1).upper()), p.group(2).strip()))
        elif line.strip() and turns:  # a wrapped line belongs to the turn before it
            num, who, text = turns[-1]
            turns[-1] = (num, who, f"{text} {line.strip()}")
        elif line.strip():
            sys.exit(f"{path}: cannot read line {line!r}. Use 'DOCTOR: ...' / 'PATIENT: ...' lines.")
    if not turns:
        sys.exit(f"{path}: no conversation lines found")
    return {"id": cid, "turns": turns}


def user_message(conv: dict) -> str:
    return "Conversation:\n" + "\n".join(f"[{n}] {who}: {text}" for n, who, text in conv["turns"])


# ------------------------------------------------------------------ 2. ask the model
def ask(server: str, conv: dict, max_tokens: int, timeout: int) -> str:
    body = {"messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": user_message(conv)}],
            "temperature": 0.0, "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": SCHEMA}}}
    req = urllib.request.Request(server.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        hint = " (conversation too long for the context: start llama-server with a larger -c)" if e.code == 400 else ""
        sys.exit(f"{conv['id']}: server answered {e.code}{hint}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach llama-server at {server} ({e.reason}). Start it first, see conversation_to_excel/README.md")
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        print(f"  warning: {conv['id']}: answer cut off at {max_tokens} tokens; raise --max-tokens", file=sys.stderr)
    return choice["message"]["content"]


# ------------------------------------------------------------------ 3. check the answer
def parse(text: str, valid_lines: set) -> dict:
    out = {"patient": {f: "" for f in PATIENT_FIELDS}, **{cat: [] for cat in FIELDS}, "key_messages": []}
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if start >= 0 else {}
    except json.JSONDecodeError:
        print("  warning: the answer is not valid JSON; the summary is left empty", file=sys.stderr)
        return out
    lines = lambda item: sorted({n for n in item.get("lines") or [] if isinstance(n, int) and n in valid_lines})
    if isinstance(data.get("patient"), dict):
        out["patient"] = {f: str(data["patient"].get(f) or "").strip() for f in PATIENT_FIELDS}
    out["key_messages"] = [{"message": str(m.get("message") or "").strip(), "lines": lines(m)}
                           for m in data.get("key_messages") or []
                           if isinstance(m, dict) and str(m.get("message") or "").strip()]
    for cat, fields in FIELDS.items():
        out[cat] = [{**{f: str(it.get(f) or "").strip() for f in fields}, "lines": lines(it)}
                    for it in data.get(cat) or [] if isinstance(it, dict)]
    return clean(out)


def clean(pred: dict) -> dict:
    """Same clean-up as for every reported score: placeholders -> empty, empty items dropped, duplicates merged,
    warning signs with the same action merged into one item."""
    key = lambda t: " ".join(re.findall(r"[a-z0-9]+", str(t).lower()))
    pred["patient"] = {f: ("" if PLACEHOLDER.match(v) else v) for f, v in pred["patient"].items()}
    for cat, main in MAIN.items():
        merged = {}
        for item in pred[cat]:
            item = {f: ("" if isinstance(v, str) and PLACEHOLDER.match(v) else v) for f, v in item.items()}
            if not item[main]:
                continue
            k = key(item[main])
            if k in merged:
                first = merged[k]
                first["lines"] = sorted(set(first["lines"]) | set(item["lines"]))
                for f, v in item.items():
                    if f != "lines" and not first.get(f) and v:
                        first[f] = v
            else:
                merged[k] = item
        items = list(merged.values())
        if cat == "warning_signs":
            by_action = {}
            for item in items:
                action = key(item["what_to_do"])
                if action and action in by_action:
                    first = by_action[action]
                    first["symptom"] = f"{first['symptom']}, {item['symptom']}"
                    first["lines"] = sorted(set(first["lines"]) | set(item["lines"]))
                else:
                    by_action[action or id(item)] = item
            items = list(by_action.values())
        pred[cat] = items
    return pred


# ------------------------------------------------------------------ 4. write the Excel (team layout)
def ranges(lines) -> str:
    xs, out, i = sorted({int(x) for x in lines or []}), [], 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[j] + 1:
            j += 1
        out.append(str(xs[i]) if i == j else f"{xs[i]}-{xs[j]}")
        i = j + 1
    return ", ".join(out)


def val(x, default=NM) -> str:
    return str(x).strip() if str(x or "").strip() else default


def short(cid: str) -> str:
    m = re.search(r"(D2N\d+)", cid)
    return m.group(1) if m else cid


def build_sheets(summaries: dict) -> dict:
    s = {k: [] for k in ["Patients", "Medication", "Lab", "Imaging", "Follow-up", "Diagnosis", "Action Taken",
                         "Behavior & Aids", "Warning Signs", "Unexplained Symptoms", "Key messages"]}
    for cid, c in summaries.items():
        p = c["patient"]
        base = {"Conversation": short(cid), "Patient": val(p.get("name"), "")}
        s["Patients"].append({**base, "Age": val(p.get("age"), ""), "Sex": val(p.get("sex"), ""),
                              "Reason for visit": val(p.get("reason_for_visit"), ""), "Full name in SIMORD": cid,
                              "Medication": len(c["medication"]), "Lab": len(c["lab"]), "Imaging": len(c["imaging"]),
                              "Follow-up": len(c["followup"]), "Diagnosis": len(c["diagnosis"]),
                              "Action Taken": len(c["action_taken"]), "Behavior & Aids": len(c["behavior"]),
                              "Warning Signs": len(c["warning_signs"]),
                              "Unexplained Symptoms": len(c["unexplained_symptoms"])})
        for m in c["medication"]:
            s["Medication"].append({**base, "Name": m["name"], "New / changed / discontinued": m["status"],
                                    "Dose": val(m["dose"]), "How often": val(m["frequency"]),
                                    "How long": val(m["duration"]), "What for": val(m["reason"]),
                                    "Side effects": val(m["side_effects"]), "Line no.": ranges(m["lines"]),
                                    "Labeled in SIMORD?": "no"})
        for x in c["lab"]:
            what = x["name"] + (f" ({x['status']})" if x["status"] not in ("", "planned") else "")
            s["Lab"].append({**base, "What": what, "When": val(x["when"]), "Why": val(x["reason"]),
                             "Line no.": ranges(x["lines"]), "Labeled in SIMORD?": "no"})
        for x in c["imaging"]:
            what = x["name"] + (f" ({x['status']})" if x["status"] not in ("", "planned") else "")
            s["Imaging"].append({**base, "What": what, "Why": val(x["reason"]), "Line no.": ranges(x["lines"]),
                                 "Labeled in SIMORD?": "no"})
        for x in c["followup"]:
            s["Follow-up"].append({**base, "What (appointment / referral)": x["what"], "When": val(x["when"]),
                                   "With whom": val(x["with_whom"]), "Line no.": ranges(x["lines"]),
                                   "Labeled in SIMORD?": "no"})
        for x in c["diagnosis"]:
            s["Diagnosis"].append({**base, "Name": x["name"], "Confirmed / ruled out": x["status"],
                                   "Brief explanation": val(x["explanation"]), "Line no.": ranges(x["lines"]),
                                   "Labeled in SIMORD?": "no"})
        for x in c["action_taken"]:
            s["Action Taken"].append({**base, "What": x["what"], "Line no.": ranges(x["lines"]),
                                      "Labeled in SIMORD?": "no"})
        for x in c["behavior"]:
            s["Behavior & Aids"].append({**base, "What": x["what"], "How long": val(x["duration"]),
                                         "Line no.": ranges(x["lines"]), "Labeled in SIMORD?": "no"})
        for x in c["warning_signs"]:
            s["Warning Signs"].append({**base, "Symptom": x["symptom"], "What to do": val(x["what_to_do"]),
                                       "Line no.": ranges(x["lines"]), "Labeled in SIMORD?": "no"})
        for x in c["unexplained_symptoms"]:
            s["Unexplained Symptoms"].append({**base, "Symptom": x["symptom"], "Since when": val(x["since_when"]),
                                              "Next steps": val(x["next_steps"], "none discussed"),
                                              "When": NM, "With whom": NM, "Line no.": ranges(x["lines"]),
                                              "Labeled in SIMORD?": "no"})
        for m in c["key_messages"]:
            s["Key messages"].append({**base, "Message": m["message"], "Line no.": ranges(m["lines"])})
    return s


def write_excel(summaries: dict, out: Path) -> None:
    template = pd.read_excel(TEMPLATE, sheet_name=None, dtype=str)
    sheets = build_sheets(summaries)
    with pd.ExcelWriter(out) as w:
        overview = template["Overview"].copy()
        overview.loc[len(overview)] = [f"Written automatically by {MODEL_NAME} from the conversation transcripts "
                                       "(not human annotation; check before use). 'Labeled in SIMORD?' is always "
                                       "'no'. Extra: Medication 'Side effects' column and the 'Key messages' sheet, "
                                       "for the patient video.", None, None, None]
        overview.to_excel(w, sheet_name="Overview", index=False)
        for name, rows in sheets.items():
            if name == "Key messages":
                cols = ["Conversation", "Patient", "Message", "Line no."]
            else:
                cols = list(template[name].columns)
                if name == "Medication":
                    cols.insert(cols.index("What for") + 1, "Side effects")
            pd.DataFrame(rows, columns=cols).to_excel(w, sheet_name=name, index=False)
        for ws in w.sheets.values():
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(width, 8) + 2, 60)
            ws.freeze_panes = "C2" if ws.title != "Overview" else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("conversations", nargs="+", type=Path, help="conversation text files")
    ap.add_argument("-o", "--out", type=Path, default=Path("patient_summary.xlsx"), help="Excel to write")
    ap.add_argument("--server", default="http://127.0.0.1:8080", help="llama-server address")
    ap.add_argument("--max-tokens", type=int, default=4000)
    ap.add_argument("--timeout", type=int, default=1800, help="seconds per conversation")
    args = ap.parse_args()

    summaries = {}
    for path in args.conversations:
        conv = read_conversation(path)
        started = time.time()
        print(f"{conv['id']}: {len(conv['turns'])} lines ...", flush=True)
        answer = ask(args.server, conv, args.max_tokens, args.timeout)
        summaries[conv["id"]] = parse(answer, {n for n, _, _ in conv["turns"]})
        c = summaries[conv["id"]]
        print(f"  done in {time.time() - started:.0f} s: " +
              ", ".join(f"{k} {len(c[k])}" for k in ["diagnosis", "medication", "lab", "imaging", "followup",
                                                     "warning_signs"]), flush=True)
    write_excel(summaries, args.out)
    args.out.with_suffix(".json").write_text(json.dumps(summaries, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {args.out} and {args.out.with_suffix('.json')}")


if __name__ == "__main__":
    main()

"""Only for check.sh: pretends to be llama-server, so that all programs can be tested without a model and without a graphics card.

The answers are made up and say nothing about what a real model does. The Excel answer is an invented patient.
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EXCEL = {
    "patient": {"name": "Alex", "age": "50", "sex": "", "reason_for_visit": "a cough for two weeks"},
    "diagnosis": [{"name": "asthma", "status": "confirmed", "explanation": "", "lines": [3]}, {"name": "bronchitis", "status": "confirmed", "explanation": "cough; signs of arthritis; last blood count was normal; no suicidal thoughts", "lines": [2]}],
    "unexplained_symptoms": [{"symptom": "dry mouth", "since_when": "", "next_steps": "", "lines": [4]}],
    "medication": [{"name": "ibuprofen", "status": "new", "dose": "200 mg", "frequency": "twice a day", "duration": "", "reason": "pain", "side_effects": "", "lines": [5]}],
    "lab": [{"name": "Blood count", "status": "planned", "when": "next week", "reason": "bronchitis", "lines": [7]}],
    "imaging": [{"name": "Chest X-ray", "status": "already done", "reason": "cough", "lines": [5]}],
    "followup": [{"what": "Visit for the results", "when": "in two weeks", "with_whom": "", "lines": [7]}],
    "warning_signs": [{"symptom": "fever", "what_to_do": "call the doctor", "lines": [7]},
                      {"symptom": "more pain", "what_to_do": "increase ibuprofen dose or hospital admission", "lines": [7]}],
    "behavior": [{"what": "measure your temperature daily", "duration": "", "lines": [7]}, {"what": "avoid cold air", "duration": "", "lines": [5]}],
    "key_messages": [{"message": "Take ibuprofen twice a day.", "lines": [5]}, {"message": "Take 99 tablets.", "lines": [5]},
                     {"message": "Measure your temperature daily and call if you get a fever", "lines": [7]},
                     {"message": "Double the ibuprofen if the pain gets worse.", "lines": [5]}],
    "action_taken": [{"what": "Chest X-ray reviewed: fine", "lines": [5]}],
}


def made_up(schema: dict, user: str, name: str = ""):
    if "enum" in schema:
        return next((word for word in ("record", "none") if word in schema["enum"]), schema["enum"][0])
    kind = schema.get("type")
    if kind == "object":
        return {key: made_up(value, user, key) for key, value in schema["properties"].items()}
    if name == "given":  # check_excel.py asks whether the doctor gave this instruction
        return "temperature" in user.split("Instruction from the record:\n")[1]
    if name == "doctor_line":
        return 7
    if name == "parts":  # check_excel.py asks whether the doctor said these parts of the record
        parts = re.findall(r"^(\d+)\. (.+)$", user.split("\nParts:\n")[1], re.MULTILINE)
        return [{"part": int(number), "doctor_line": 5, "supported": "arthritis" not in text} for number, text in parts]
    if kind == "boolean":
        return name != "worry"
    if kind == "integer":
        return 1
    if kind == "array":
        if name in ("words", "symptoms", "common", "serious", "missing"):
            return []
        if name == "topics":
            return [json.loads(user.split("Term:\n")[1])]
        if name == "questions":
            return [{"question": "Why do I take ibuprofen?", "rows": ["Medication 1"]}, {"question": "Which medicines?", "rows": ["Medication 1"]}]
        return [made_up(schema["items"], user, name)]
    if name in ("unsupported", "problem"):
        return ""
    if name == "translation":
        return json.loads(user.split("Text to translate:\n")[-1])
    if name == "explanation":
        return f"{json.loads(user.split('Term:')[1].strip().splitlines()[0])} is a word from medicine. This is only a test."
    return "Your doctor told you about this at your visit."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        schema, user = body["response_format"]["json_schema"]["schema"], body["messages"][-1]["content"]
        answer = EXCEL if "key_messages" in schema["properties"] else made_up(schema, user)
        data = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()

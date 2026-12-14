"""Step 3: the side effects of the patient's medicines, from the official leaflets.

They are only shown in the tab "Medicines", and told by the avatar if the patient asks about side effects. They are never in the
video. The patient always sees apart what the doctor said and what the leaflet says.

What goes to the internet: only the name of a medicine, such as "furosemide". Nothing about the patient or the conversation.
Where it goes: api.fda.gov, the service of the US medicines agency with the official texts of all medicines that are approved there.
The link for the patient leads to the same text at DailyMed, the website of the US National Library of Medicine.

How it works. If a step fails, the patient is told to ask the doctor or pharmacist; nothing is guessed.
    1. The name must be exactly the name of a medicine there, as a brand or as a substance. "Insulin" alone is not enough.
    2. The model chooses the side effects from the text and says them in simple words. Each one needs a quote that is really in the
       text, and a second look compares both.
    3. Dangerous effects that the text names must not get lost, so fixed rules look for them, too (SERIOUS).
Done once in advance by prepare.sh: leaflets.json keeps the result, the link and the date. The website itself sends nothing.
NOT YET APPROVED by a person with medical knowledge.
"""

import argparse
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from avatar_common import EXCEL, PROMPTS, RESULTS, ask_model, friendly, json_object, note, patient_id
from avatar_sources import load_visit, stems

FILE = RESULTS / "leaflets.json"
SERVICE = "https://api.fda.gov/drug/label.json"
PAGE = "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid="
# The parts of a leaflet with side effects. First the ones that are written for patients.
PARTS = ("boxed_warning", "spl_medguide", "spl_patient_package_insert", "information_for_patients", "adverse_reactions", "warnings",
         "warnings_and_cautions", "stop_use")  # fmt: skip
LONGEST_PART, LONGEST_TEXT = 7000, 18000  # letters
# Not a part of the name
FORMS = re.compile(
    r"\b(tablets?|capsules?|oral|solution|suspension|cream|gel|ointment|spray|inhaler|injection|delayed|extended|release|er|xr|sr|dr|ec|sodium|"
    r"potassium|calcium|magnesium|hydrochloride|hcl|besylate|maleate|tartrate|succinate|mesylate|sulfate|phosphate|acetate|fumarate|monohydrate|"
    r"anhydrous|usp|extra|regular|strength|low dose)\b",
    re.IGNORECASE,
)
NOT_A_MEDICINE = re.compile(r"\b(medicines?|medications?|pills?|drugs?|chemotherapy|antibiotics?|vitamins?|pump|therapy|treatment|painkillers?|inhalers?)\b|^insulins?$", re.IGNORECASE)
# What the text must name, and how the patient hears it. These words need the approval of a person with medical knowledge.
SERIOUS = {
    r"anaphyla|angioedema|serious allergic|severe allergic": "a strong allergic reaction, with a swollen face or trouble breathing",
    r"stevens.johnson|toxic epidermal|erythema multiforme|exfoliative": "a rash with blisters or peeling skin",
    r"hepat(itis|otoxic|ic failure|ic necrosis)|liver (failure|damage|injury)|jaundice": "yellow skin or eyes, or dark urine",
    r"gastrointestinal bleeding|gi bleeding|stomach bleeding|hemorrhage|haemorrhage|\bulceration": "heavy bleeding, black stools or vomiting blood",
    r"agranulocytosis|aplastic anemia|neutropenia|thrombocytopenia": "fever with a sore throat, or bruises without a reason",
    r"hearing loss|deafness|ototoxic": "hearing loss or ringing in the ears",
    r"pancreatitis": "very strong pain in the belly",
    r"rhabdomyolysis|myopathy": "strong muscle pain or weakness",
    r"lactic acidosis": "fast breathing with strong weakness or sleepiness",
    r"suicid": "thoughts about hurting yourself",
    r"seizure|convulsion": "a seizure",
    r"myocardial infarction|heart attack|\bstroke\b": "chest pain, or sudden weakness on one side of the body",
    r"severe hypoglyc|hypoglyc\w+ coma": "very low blood sugar, with shaking, sweating or confusion",
    r"kidney failure|renal failure|acute (kidney|renal)": "much less urine than usual",
}
NEGATED = re.compile(r"\b(no|not|without|never)\b[^.;]{0,40}$", re.IGNORECASE)
ASKS = re.compile(r"\bside[- ]?effects?\b|\badverse (effects?|reactions?)\b", re.IGNORECASE)
NONE_FOUND = "I didn't find an official leaflet for this medicine, so please ask your doctor or pharmacist about side effects."
NOT_SAID = "Your doctor didn't talk about side effects."
MORE = "These are not all possible side effects. If you notice something new, please ask your doctor or pharmacist."


def plain(name: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", FORMS.sub(" ", name.lower())))


def names_of(row: dict) -> list[str]:
    """"Lasix (furosemide) 40 mg" gives "lasix" and "furosemide". Only letters, so that nothing else can be sent."""
    name = row["facts"]["Name"]
    found = [re.sub(r"\([^)]*\)", " ", name), *re.findall(r"\(([^)]*)\)", name)]
    result = []
    for text in found:
        text = " ".join(re.findall(r"[a-z][a-z-]+", FORMS.sub(" ", re.sub(r"\d\S*( ?(mg|mcg|ml|units?|percent|milligrams?))?", " ", text.lower()))))
        if text and len(text.split()) <= 3 and not NOT_A_MEDICINE.search(text):
            result.append(text)
    return list(dict.fromkeys(result))


def fetch(name: str) -> tuple[list[dict], str]:
    """The leaflets that the service has for this name, and the problem if there was one."""
    search = " OR ".join(f'openfda.{field}:"{name}"' for field in ("brand_name", "generic_name", "substance_name"))
    address = f"{SERVICE}?{urllib.parse.urlencode({'search': search, 'limit': 100})}"
    request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return json.loads(response.read())["results"], ""
        except urllib.error.HTTPError as error:
            if error.code == 404:  # the service has no such medicine
                return [], ""
            problem = f"the service answered {error.code}"
        except (OSError, ValueError, KeyError) as error:
            problem = f"the service could not be reached: {error!r}"
    return [], problem


def choose(name: str, leaflets: list[dict]) -> dict | None:
    """The leaflet that has exactly this medicine, if possible with a text for patients, and the newest one."""

    def score(leaflet: dict) -> tuple:
        about = leaflet["openfda"]
        written = [len(" ".join(leaflet.get(part, []))) > 200 for part in ("spl_medguide", "spl_patient_package_insert", "adverse_reactions", "information_for_patients")]
        return "ORAL" in about.get("route", []), any(written[:2]), sum(written), leaflet.get("effective_time", "")

    def same(leaflet: dict) -> bool:
        about = leaflet.get("openfda", {})
        substances = about.get("substance_name", [])
        if plain(name) in map(plain, about.get("generic_name", []) + (substances if len(substances) == 1 else [])):
            return True
        return plain(name) in map(plain, about.get("brand_name", []))

    good = [leaflet for leaflet in leaflets if same(leaflet) and any(leaflet.get(part) for part in PARTS) and leaflet.get("set_id")]
    return max(good, key=score, default=None)


def text_of(leaflet: dict) -> str:
    """The parts about side effects. A long text for patients has them in its middle."""
    texts, total = [], 0
    for part in PARTS:
        text = " ".join(" ".join(leaflet.get(part, [])).split())
        if not text or total >= LONGEST_TEXT:
            continue
        if len(text) > LONGEST_PART and (found := re.search(r"side effects", text, re.IGNORECASE)):
            text = text[max(0, found.start() - 200) :]
        texts.append(text[:LONGEST_PART])
        total += len(texts[-1])
    return "\n\n".join(texts)


def dangerous(text: str) -> list[str]:
    """What the fixed rules find, in fixed words."""
    found = []
    for pattern, words in SERIOUS.items():
        if any(not NEGATED.search(text[max(0, m.start() - 60) : m.start()]) for m in re.finditer(pattern, text, re.IGNORECASE)):
            found.append(words)
    return found


def side_effects(model: str, text: str) -> tuple[list[str], list[str], list[str]]:
    """The common and the serious side effects in simple words, and what was rejected."""
    item = json_object(quote={"type": "string"}, simple={"type": "string"})
    reply = ask_model(
        model,
        (PROMPTS / "leaflet.txt").read_text(encoding="utf-8").strip(),
        f"Leaflet:\n{text}",
        json_object(common={"type": "array", "items": item, "maxItems": 6}, serious={"type": "array", "items": item, "maxItems": 8}),
        longest=1500,
    ) or {"common": [], "serious": []}
    source, rejected = " ".join(re.findall(r"[a-z0-9]+", text.lower())), []
    lists: dict[str, list[str]] = {"common": [], "serious": []}
    fixed = dangerous(text)
    for kind, result in lists.items():
        for found in reply[kind]:
            if kind == "serious" and any(
                words in fixed and re.search(pattern, f"{found['quote']} {found['simple']}", re.IGNORECASE) for pattern, words in SERIOUS.items()
            ):
                continue  # the fixed words already say it
            quote, simple = " ".join(re.findall(r"[a-z0-9]+", found["quote"].lower())), " ".join(found["simple"].split()).strip(" .")
            if not quote or quote not in source or not simple or len(simple.split()) > 10 or re.search(r"\d", simple):
                rejected.append(f'"{simple}", because the leaflet does not say "{found["quote"]}", or it is too long')
                continue
            verdict = ask_model(
                model, (PROMPTS / "leaflet_check.txt").read_text(encoding="utf-8").strip(),
                f"Leaflet: {json.dumps(found['quote'])}\nSimple version: {json.dumps(simple)}", json_object(same={"type": "boolean"}), longest=50,
            )  # fmt: skip
            if not verdict or not verdict["same"]:
                rejected.append(f'"{simple}" for "{found["quote"]}", because the second look says that it is not the same')
                continue
            simple = simple if simple[1:2].isupper() else simple[:1].lower() + simple[1:]
            if simple.lower() not in {known.lower() for known in lists["common"] + lists["serious"]}:
                result.append(simple)
    # The fixed words come first, because they also say what the patient would notice.
    others = []
    for words in lists["serious"]:
        # The same effect in other words, such as "ringing in the ears" after "hearing loss or ringing in the ears"
        if not any(stems(words) <= stems(known) or 3 * len(stems(words) & stems(known)) >= 2 * len(stems(words)) for known in [*fixed, *others] if stems(words)):
            others.append(words)
    return lists["common"], fixed + others, rejected


def leaflet_row(number: int, name: str, entry: dict) -> dict:
    """In the same form as the rows of the Excel, so that the avatar can use it."""
    return {"id": f"Side effects {number}", "sheet": "Side effects", "lines": "", "facts": {
        "Medicine": name, "Often, as the official leaflet says (not the doctor)": "; ".join(entry["common"]),
        "Dangerous, as the official leaflet says (not the doctor)": "; ".join(entry["serious"]),
    }}  # fmt: skip


def saved() -> dict[str, dict]:
    """What was found, for the id of each medicine."""
    return json.loads(FILE.read_text(encoding="utf-8"))["medicines"] if FILE.exists() else {}


def from_leaflet(entry: dict) -> list[str]:
    """The complete sentences for the patient."""
    if not entry.get("link") or not (entry["common"] or entry["serious"]):
        return [NONE_FOUND]
    text = ["This comes from the official leaflet, not from your doctor."]
    if entry["common"]:
        text.append(f"The leaflet names these side effects: {'; '.join(entry['common'])}.")
    if entry["serious"]:
        text.append(f"Please get medical help right away if you notice one of these: {'; '.join(entry['serious'])}.")
    return [*text, MORE]


def from_doctor(row: dict) -> str:
    from avatar_medicines import value

    said = value(row, "Side effects")
    return f"Your doctor said this about side effects: {said}." if said else NOT_SAID


def spoken_leaflet(row: dict) -> str:
    facts = list(row["facts"].values())
    entry = {"link": "yes", "common": [x for x in facts[1].split("; ") if x], "serious": [x for x in facts[2].split("; ") if x]}
    return " ".join(from_leaflet(entry))


def asked_side_effects(question: str, rows: list[dict]) -> dict | None:
    """The answer to a question such as "What are the side effects of Lasix?", in fixed words, or None for all other questions."""
    from avatar_medicines import short_name

    if not ASKS.search(question):
        return None
    mine, found = [row for row in rows if row["sheet"] == "Medication" and row["facts"].get("New / changed / discontinued") != "discontinued"], saved()
    entries = {row["id"]: found.get(row["id"], {}) for row in mine}
    named = [row for row in mine if any(re.search(rf"\b{re.escape(n)}\b", question, re.IGNORECASE) for n in [short_name(row), *names_of(row), *entries[row["id"]].get("names", [])])]
    if not named:
        new = [row for row in mine if row["facts"].get("New / changed / discontinued") == "new"]
        if len(mine) == 1 or len(new) == 1 and re.search(r"\bnew\b", question, re.IGNORECASE):
            named = mine if len(mine) == 1 else new
    if len(named) != 1:
        if not mine:
            return None
        names = [short_name(row) for row in mine]
        return {"text": f"Please ask me about one medicine at a time. You can choose from these: {', '.join(names)}.", "rows": [], "links": []}
    row, entry = named[0], entries[named[0]["id"]]
    links = [{"name": "DailyMed (US National Library of Medicine)", "topic": short_name(row), "url": entry["link"]}] if entry.get("link") else []
    return {"text": " ".join([from_doctor(row), *from_leaflet(entry)]), "rows": [row], "links": links}


def main() -> None:
    parser = argparse.ArgumentParser(description="Get the side effects of the patient's medicines from the official leaflets.")
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    _, rows, _ = load_visit(args.model, EXCEL, patient_id())
    result, lines = {}, []
    for row in rows:
        if row["sheet"] != "Medication":
            continue
        entry = {"names": [], "link": "", "date": "", "common": [], "serious": []}
        names = names_of(row)
        for name in names:
            leaflets, problem = fetch(name)
            if problem:
                print(f"WARNING: {name}: {problem}", flush=True)
                lines.append(f"- {name}: {problem}")
            if leaflet := choose(name, leaflets):
                common, serious, rejected = side_effects(args.model, text_of(leaflet))
                about, day = leaflet["openfda"], leaflet.get("effective_time", "")
                known = [n.lower() for n in about.get("brand_name", []) + about.get("generic_name", []) if len(n.split()) <= 3]
                entry = {"names": list(dict.fromkeys([*names, *known])), "link": PAGE + leaflet["set_id"], "date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "common": common, "serious": serious}
                lines += [f"- {friendly(row['facts']['Name'])}: {entry['link']} (leaflet of {entry['date']}, read on {date.today()})",
                          f"    often: {'; '.join(common) or 'nothing'}", f"    dangerous: {'; '.join(serious) or 'nothing'}", *(f"    rejected: {text}" for text in rejected)]  # fmt: skip
                break
        else:
            lines.append(f"- {friendly(row['facts']['Name'])}: no official leaflet found, the patient is told to ask the doctor or pharmacist")
        result[row["id"]] = entry
    FILE.write_text(json.dumps({"about": f"From {SERVICE}, shortened by {args.model}. NOT YET APPROVED by a person with medical knowledge.", "medicines": result}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    note("3_leaflets", ["=== 3. Side effects from the official leaflets: a person with medical knowledge must read them", "Only the names of the medicines were sent to the internet.", *(lines or ["The patient has no medicines."])])
    print("\n".join(lines) or "no medicines")


if __name__ == "__main__":
    main()

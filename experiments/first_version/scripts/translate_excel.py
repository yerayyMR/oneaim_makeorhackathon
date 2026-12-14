"""Translate a German Excel file to English with a local Ollama model, without changing its format.

Only the texts change: cells, sheet names (also inside formulas) and the entries of dropdown lists. Colours, column widths, filters and
frozen rows stay as they are, and the script checks this at the end. The original file is never modified.

Normally started by scripts/submit_translation.sh, which also starts the Ollama server. Once everything is translated,
no server or GPU is needed, so after correcting the glossary this is enough:
    python scripts/translate_excel.py <file.xlsx> --model <same model>

Accuracy:
    - prompts/translation_glossary.json: "exact" is used word for word when it is the whole text (headers, yes/no,
      corrections); "terms" are hints for the model.
    - Every translation is checked for changed numbers, left/right, lost negations and leftover German. If a check
      fails, the model tries again. What still fails is marked in review.tsv.

Outputs:
    <file>_EN.xlsx                              next to the original
    runs/translation_<file>_<model>/review.tsv  German and English side by side, the ones to check first
    runs/translation_<file>_<model>/translations.json   finished translations; makes the script resumable

To correct a translation, add it to "exact" and run again. After changing "terms", delete translations.json first.
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import openpyxl

PROJECT = Path(__file__).resolve().parent.parent
GLOSSARY = PROJECT / "prompts" / "translation_glossary.json"
BATCH = 15
ATTEMPTS = 3
# Columns with names, identifiers and line numbers. Only "exact" entries are replaced here.
KEEP_COLUMNS = {"Gespräch", "Patient", "Voller Name in SIMORD", "Zeilen-Nr."}
MONTHS = (
    "January February March April May June July August September October November December"
).split()

INSTRUCTIONS = """You are a professional medical translator. Translate texts from German to American English. They are cells of a spreadsheet that summarises conversations between doctors and patients.

Rules:
- Translate completely and exactly. Do not add, leave out, explain or correct anything.
- Keep the style: short notes stay short notes, not full sentences. Keep punctuation, brackets, quotation marks and symbols.
- Keep every number as digits: "1x täglich" is "1x daily", "2 Wochen" is "2 weeks". Write decimals with a point: "7,5 mg" is "7.5 mg".
- Use the usual English medical terms and abbreviations. Translate German abbreviations such as "z. B.", "ggf.", "ca.", "v. a.", "bds.".
- Use the English spelling of drug names, such as "Omeprazol": "omeprazole". Keep brand names, and do not replace a drug name by another name.
- Keep names of people, the word SIMORD and identifiers such as D2N093.
- Be careful with left and right, negations, and how certain something is ("möglich", "wahrscheinlich", "Verdacht auf").

Always use these translations when the words occur:
"""


def normalize_dates(text: str) -> str:
    """Write 4.3.21 as 4 March 2021, because 4/3/21 would be April 3 for an American reader."""

    def replace(match: re.Match) -> str:
        day, month, year = map(int, match.groups())
        if not 1 <= month <= 12:
            return match[0]
        return f"{day} {MONTHS[month - 1]} {year + 2000 if year < 100 else year}"

    return re.sub(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})\b", replace, text)


def numbers(text: str) -> Counter:
    return Counter(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", ".", text)))


def find_problems(german: str, english: str) -> list[str]:
    """Simple checks for mistakes that would change the medical meaning."""

    def has(pattern: str, text: str) -> bool:
        return re.search(pattern, text, re.IGNORECASE) is not None

    if not english.strip():
        return ["empty translation"]
    problems = []
    before, after = numbers(normalize_dates(german)), numbers(english)
    if before != after:
        problems.append(
            f"numbers differ: missing {sorted((before - after).elements())}, added {sorted((after - before).elements())}"
        )
    if has(r"\d,\d(?!\d\d)", english):
        problems.append("decimal comma")
    for name, source, target in (
        ("right", r"\brechts|\brechte[rnms]?\b", r"\bright"),
        ("left", r"\blinks|\blinke[rnms]?\b", r"\bleft"),
    ):
        if has(source, german) != has(target, english):
            problems.append(f"'{name}' is only in one of the two texts")
    if has(r"\b(nicht|kein\w*|ohne|nie|weder)\b", german) and not has(
        r"\b(no|not|non|none|never|without|neither|nor|cannot|un\w+|in\w+able)\b|n't",
        english,
    ):
        problems.append("negation may be lost")
    if has(
        r"[äöüß]|\b(und|der|das|den|dem|nicht|mit|bei|von|für|oder|ohne|nach|seit|wird|ist|keine?|z\. ?B|ggf|ca)\b",
        english,
    ):
        problems.append("German words left")
    if len(english) > 2 * len(german) + 20 or len(english) < 0.4 * len(german):
        problems.append("unusual length")
    return problems


def ask_model(url: str, model: str, system: str, user: str, keys: list[str], seed: int) -> dict:
    """One translation per key. The schema makes it impossible to skip or merge texts."""
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "think": False,
        "format": {
            "type": "object",
            "properties": {key: {"type": "string"} for key in keys},
            "required": keys,
        },
        "options": {
            "temperature": 0 if seed == 0 else 0.3,
            "seed": seed,
            "num_ctx": int(os.environ.get("OLLAMA_CONTEXT_LENGTH", 8192)),
            "num_predict": 4000,
        },
    }
    request = urllib.request.Request(
        f"{url}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    # The server is on this machine, so never go through a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=1800) as response:
            content = json.loads(response.read())["message"]["content"]
    except urllib.error.HTTPError as error:
        sys.exit(f"Error: Ollama answered {error.code}: {error.read().decode(errors='replace')}")
    except urllib.error.URLError as error:
        sys.exit(
            f"Error: no answer from Ollama at {url}: {error.reason}. There are texts left to translate, "
            "so start this with scripts/submit_translation.sh"
        )
    try:
        answer = json.loads(content)
    except ValueError:  # cut off; the texts are then tried one by one
        return {}
    return {key: value.strip() for key, value in answer.items() if isinstance(value, str)}


def translate_batch(url: str, model: str, system: str, batch: list[tuple[str, str]]) -> dict:
    """Translate (text, place) pairs together, then repeat the ones with problems one by one."""

    def line(key: str, text: str, place: str) -> str:
        return f"{key} ({place}): {json.dumps(normalize_dates(text), ensure_ascii=False)}"

    keys = [str(i) for i in range(1, len(batch) + 1)]
    user = (
        "Translate these texts. The place in the spreadsheet is in brackets; it is only context.\n"
        + "\n".join(line(key, *item) for key, item in zip(keys, batch))
    )
    answer = ask_model(url, model, system, user, keys, 0)
    result = {}
    for key, (text, place) in zip(keys, batch):
        best = answer.get(key, "")
        problems = find_problems(text, best)
        for attempt in range(1, ATTEMPTS):
            if not problems:
                break
            retry = (
                f"Translate this text.\n{line('1', text, place)}\n\n"
                f"An earlier translation was {json.dumps(best, ensure_ascii=False)}. "
                f"An automatic check reported: {'; '.join(problems)}. Correct it if the report is right."
            )
            candidate = ask_model(url, model, system, retry, ["1"], attempt).get("1", "")
            candidate_problems = find_problems(text, candidate)
            if len(candidate_problems) < len(problems):
                best, problems = candidate, candidate_problems
        if best:
            result[text] = best
    return result


def dropdown_entries(validation) -> list[str]:
    formula = validation.formula1 or ""
    if validation.type == "list" and formula.startswith('"'):
        return formula.strip('"').split(",")
    return []


def collect_texts(workbook) -> tuple[dict[str, str], set[str]]:
    """Every text to translate with the place where it is first used, and the texts to keep."""
    texts, kept = {}, set()
    for sheet in workbook:
        texts.setdefault(sheet.title, "sheet name")
        headers = {cell.column: cell.value for cell in sheet[1]}
        for cell in (cell for row in sheet.iter_rows() for cell in row):
            if cell.data_type == "f" or not isinstance(cell.value, str) or not re.search(
                r"[^\W\d_]", cell.value
            ):
                continue
            header = headers.get(cell.column)
            if cell.row > 1 and header in KEEP_COLUMNS:
                kept.add(cell.value)
            else:
                place = "column header" if cell.row == 1 else f"column {header}"
                texts.setdefault(cell.value, f"sheet {sheet.title}, {place}")
        for validation in sheet.data_validations.dataValidation:
            for entry in dropdown_entries(validation):
                texts.setdefault(entry, f"sheet {sheet.title}, dropdown list")
    return texts, kept


def translate_formula(formula: str, translations: dict) -> str:
    """Translate the sheet names and the quoted texts in a formula, such as COUNTIF('Labor'!A:A,"ja")."""

    def replace(match: re.Match) -> str:
        literal, quoted, plain = match.groups()
        if literal is not None:
            return f'"{translations.get(literal, literal)}"'
        name = quoted.replace("''", "'") if quoted is not None else plain
        return "'" + translations.get(name, name).replace("'", "''") + "'!"

    return re.sub(r"""\"([^"]*)\"|'((?:[^']|'')+)'!|(\w+)!""", replace, formula)


def apply_translations(workbook, translations: dict, exact: dict) -> None:
    for sheet in workbook:
        headers = {cell.column: cell.value for cell in sheet[1]}
        for cell in (cell for row in sheet.iter_rows() for cell in row):
            if cell.data_type == "f":
                cell.value = translate_formula(cell.value, translations)
            elif isinstance(cell.value, str):
                keep = cell.row > 1 and headers.get(cell.column) in KEEP_COLUMNS
                cell.value = (exact if keep else translations).get(cell.value, cell.value)
        for validation in sheet.data_validations.dataValidation:
            entries = [translations[entry] for entry in dropdown_entries(validation)]
            if any("," in entry for entry in entries):
                sys.exit(f"Error: a dropdown entry cannot contain a comma: {entries}. Add it to {GLOSSARY}")
            if entries:
                validation.formula1 = '"' + ",".join(entries) + '"'
    titles = [translations[sheet.title] for sheet in workbook]
    for title in titles:
        if len(title) > 31 or re.search(r"[\[\]:*?/\\]", title) or titles.count(title) > 1:
            sys.exit(f"Error: {title!r} cannot be used as a sheet name. Add a shorter one to {GLOSSARY}")
    # Two steps, so that a new name never collides with an old one.
    for number, sheet in enumerate(workbook.worksheets):
        sheet.title = f"tmp{number}"
    for sheet, title in zip(workbook.worksheets, titles):
        sheet.title = title


def restore_results(original: Path, output: Path) -> None:
    """Excel files store the last result of every formula, but openpyxl leaves it out. Without it, the numbers are
    missing in previews and in the protected view of Excel. The translation does not change any result."""
    sheets = openpyxl.load_workbook(original, data_only=True).worksheets
    temporary = output.with_suffix(".tmp")
    with zipfile.ZipFile(output) as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            content = source.read(item)
            if match := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename):
                sheet = sheets[int(match[1]) - 1]

                def fill(cell: re.Match) -> str:
                    result = sheet[cell[2]].value
                    return f"{cell[1]}<v>{result}</v>" if type(result) in (int, float) else cell[0]

                content = re.sub(
                    r'(<c r="([A-Z]+\d+)"[^>]*><f>[^<]*</f>)<v\s*(?:/>|></v>)', fill, content.decode("utf-8")
                ).encode("utf-8")
            target.writestr(item, content)
    temporary.replace(output)


def describe_format(path: Path) -> list:
    """Everything except the texts, to compare the original with the translation."""
    description = []
    results = openpyxl.load_workbook(path, data_only=True).worksheets
    for sheet, result in zip(openpyxl.load_workbook(path).worksheets, results):
        cells = [
            (
                cell.coordinate, cell.data_type, cell.number_format, repr(cell.font), repr(cell.fill),
                repr(cell.border), repr(cell.alignment), repr(cell.protection),
                None if cell.data_type == "s" else result[cell.coordinate].value,
            )
            for row in sheet.iter_rows() for cell in row
        ]  # fmt: skip
        description.append({
            "cells": cells,
            "columns": {k: (v.width, v.hidden, v.min, v.max) for k, v in sheet.column_dimensions.items()},
            "rows": {k: (v.height, v.hidden) for k, v in sheet.row_dimensions.items()},
            "merged": sorted(map(str, sheet.merged_cells.ranges)),
            "frozen": sheet.freeze_panes,
            "filter": sheet.auto_filter.ref,
            "dropdowns": [(str(v.sqref), v.type) for v in sheet.data_validations.dataValidation],
            "conditional": [str(c.sqref) for c in sheet.conditional_formatting],
            "state": sheet.sheet_state,
        })  # fmt: skip
    return description


def main() -> None:
    parser = argparse.ArgumentParser(description="Translate a German Excel file to English, keeping its format.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--model", default="qwen3:32b-q8_0")
    parser.add_argument("--output", type=Path, help="default: <file>_EN.xlsx")
    parser.add_argument("--limit", type=int, help="quick test: translate only this many texts, write no Excel file")
    args = parser.parse_args()
    output = args.output or args.file.with_name(f"{args.file.stem}_EN.xlsx")
    if output.resolve() == args.file.resolve():
        sys.exit("Error: the output would overwrite the original.")
    url = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    if not url.startswith("http"):
        url = f"http://{url}"

    glossary = json.loads(GLOSSARY.read_text(encoding="utf-8"))
    exact = glossary["exact"]
    system = INSTRUCTIONS + "\n".join(
        f"- {german}: {english}" for part in ("exact", "terms") for german, english in glossary[part].items()
    )
    workbook = openpyxl.load_workbook(args.file)
    texts, kept = collect_texts(workbook)

    folder = PROJECT / "runs" / re.sub(r"[/:\s]", "-", f"translation_{args.file.stem}_{args.model}")
    folder.mkdir(parents=True, exist_ok=True)
    cache_file = folder / "translations.json"
    done = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}

    todo = [(text, place) for text, place in texts.items() if text not in exact and text not in done]
    todo = todo[: args.limit]
    print(f"{len(texts)} different texts, {len(todo)} to translate with {args.model}", flush=True)
    for start in range(0, len(todo), BATCH):
        done |= translate_batch(url, args.model, system, todo[start : start + BATCH])
        temporary = cache_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")
        temporary.replace(cache_file)
        print(f"{min(start + BATCH, len(todo))}/{len(todo)}", flush=True)

    translations = {text: exact.get(text) or done.get(text) for text in texts}
    rows = [
        ("; ".join(find_problems(text, english)) if text not in exact else "", place, text, english)
        for text, place in texts.items()
        if (english := translations[text])
    ]
    rows.sort(key=lambda row: not row[0])  # the ones to check come first
    review = folder / "review.tsv"
    with review.open("w", encoding="utf-8-sig", newline="") as table:
        writer = csv.writer(table, delimiter="\t")
        writer.writerow(("check", "place", "german", "english"))
        writer.writerows(rows)
    print(f"{sum(bool(row[0]) for row in rows)} translations to check, first in {review}")

    missing = [text for text, english in translations.items() if not english]
    if args.limit is not None:
        print("No Excel file, because of --limit.")
        return
    if missing:
        sys.exit(f"Error: {len(missing)} texts have no translation, run again. First one: {missing[0]!r}")
    german_names = [text for text in kept if text not in exact and find_problems(text, text)]
    if german_names:
        print(f"Warning: kept as they are, but they look German: {german_names}")

    apply_translations(workbook, translations, exact)
    workbook.save(output)
    restore_results(args.file, output)
    if describe_format(args.file) != describe_format(output):
        sys.exit(f"Error: the format of {output} differs from the original.")
    print(f"Format identical to the original. Written: {output}")


if __name__ == "__main__":
    main()

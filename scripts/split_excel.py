"""Split the 63 patients of the Excel file into 13 for the final test and 50 for training, in 5 parts (folds).

Usage: python scripts/split_excel.py        (needs openpyxl; no GPU)
Output: data/excel_split.json

Every group gets a similar mix of conversation types, of patients who have rows in each category, and of rows. To do
that, we try many random splits and keep the most even one. The same seed always gives the same split.
"""

import json
import random
import sys
from pathlib import Path

import openpyxl

PROJECT = Path(__file__).resolve().parent.parent
EXCEL = PROJECT / "Doctor_Conversations_Train_all_63_EN.xlsx"
OUTPUT = PROJECT / "data" / "excel_split.json"
SEED, TRIES, TEST, FOLDS = 1, 20000, 13, 5
CATEGORIES = ["Medication", "Lab", "Imaging", "Follow-up", "Diagnosis", "Action Taken", "Behavior & Aids",
              "Warning Signs", "Unexplained Symptoms"]  # fmt: skip
# We already worked with these, so they cannot be a fair test.
ALREADY_USED = {
    "D2N093": "Lawrence: prompts, tests and video were written around this patient",
    "D2N039": "example in the prompts of extract_orders.py",
    "D2N047": "example in the prompts of extract_orders.py",
    "D2N081": "example in the prompts of extract_orders.py",
    "D2N131": "example in the prompts of extract_orders.py",
}


def read_patients() -> dict[str, dict]:
    book = openpyxl.load_workbook(EXCEL, read_only=True)
    patients = {}
    for row in book["Patients"].iter_rows(min_row=2, values_only=True):
        if row[5]:
            kind = next(k for k in ("virtassist", "virtscribe", "primock", "aci") if k in row[5].replace("acibench", ""))
            patients[row[0]] = {"id": row[5], "kind": kind, "rows": dict.fromkeys(CATEGORIES, 0)}
    for category in CATEGORIES:
        for row in book[category].iter_rows(min_row=2, values_only=True):
            if row[0] in patients:
                patients[row[0]]["rows"][category] += 1
    return patients


def features(patient: dict) -> list[float]:
    kinds = [float(patient["kind"] == kind) for kind in ("aci", "virtassist", "virtscribe", "primock")]
    has = [float(count > 0) for count in patient["rows"].values()]
    return kinds + has + [sum(patient["rows"].values()) / 16]  # 16 rows are typical


def most_even(names: list[str], sizes: list[int], table: dict[str, list[float]], fixed: set[str], rng) -> list[list[str]]:
    """Split names into groups of these sizes. Names in fixed never go into the first group."""
    wanted = [sum(column) / len(names) for column in zip(*(table[name] for name in names))]
    best = None
    for _ in range(TRIES):
        free = [name for name in names if name not in fixed]
        first = rng.sample(free, sizes[0])
        rest = [name for name in names if name not in first]
        rng.shuffle(rest)
        groups, start = [first], 0
        for size in sizes[1:]:
            groups.append(rest[start : start + size])
            start += size
        unevenness = sum(
            (sum(column) / len(group) - goal) ** 2
            for group in groups
            for column, goal in zip(zip(*(table[name] for name in group)), wanted)
        )
        if best is None or unevenness < best[0]:
            best = (unevenness, groups)
    return best[1]


def main() -> None:
    if OUTPUT.exists():
        sys.exit(f"Error: {OUTPUT} exists. A new split would make old results worthless; delete it only on purpose.")
    patients = read_patients()
    conversations = {c["id"] for c in json.loads((PROJECT / "data" / "train.json").read_text(encoding="utf-8"))}
    assert {p["id"] for p in patients.values()} == conversations, "the Excel file and train.json have other patients"
    assert set(ALREADY_USED) <= set(patients)

    table = {name: features(patient) for name, patient in patients.items()}
    rng = random.Random(SEED)
    names = sorted(patients)
    test, train = most_even(names, [TEST, len(names) - TEST], table, set(ALREADY_USED), rng)
    train.sort()
    folds = most_even(train, [len(train) // FOLDS] * FOLDS, table, set(), rng)

    OUTPUT.write_text(
        json.dumps(
            {
                "about": "test: use once, at the very end, and do not read before. folds: train on four, check on the "
                "fifth, five times. Made by scripts/split_excel.py",
                "never_in_test": ALREADY_USED,
                "test": {name: patients[name]["id"] for name in sorted(test)},
                "folds": [{name: patients[name]["id"] for name in sorted(fold)} for fold in folds],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    groups = {"all": names, "test": test, **{f"fold {n}": fold for n, fold in enumerate(folds, start=1)}}
    print(f"{'patients with':22}" + "".join(f"{name:>8}" for name in groups))
    print(f"{'(number of patients)':22}" + "".join(f"{len(group):8}" for group in groups.values()))
    for kind in ("aci", "virtassist", "virtscribe", "primock"):
        print(f"type {kind:17}" + "".join(f"{sum(patients[n]['kind'] == kind for n in g):8}" for g in groups.values()))
    for category in CATEGORIES:
        print(f"{category:22}" + "".join(f"{sum(patients[n]['rows'][category] > 0 for n in g):8}" for g in groups.values()))
    print(f"{'rows per patient':22}" + "".join(f"{sum(sum(patients[n]['rows'].values()) for n in g) / len(g):8.1f}" for g in groups.values()))


if __name__ == "__main__":
    main()

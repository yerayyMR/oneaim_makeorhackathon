"""Only for the report: put the new Excel next to the one that the team made earlier, for a person to compare.

This is the last step of prepare.sh, and no other program reads its output. So the old Excel cannot influence the tabs, the video
or the answers. Patients that are not in the old Excel, such as the ones of the test set, have nothing to compare.
"""

import sys
from pathlib import Path

import openpyxl
from avatar_common import MODEL_EXCEL, load_rows, note, patient_id
from avatar_sources import stems


def main() -> None:
    old_file, patient, title = Path(sys.argv[1]), patient_id(), "=== 6. MedGemma's Excel, before the check, next to the one that the team made earlier"
    sheet = openpyxl.load_workbook(old_file, read_only=True)["Patients"] if old_file.exists() else None
    if sheet is None or patient not in {line[0] for line in sheet.iter_rows(values_only=True)}:
        note("6_comparison", [title, f"{patient} is not in the earlier Excel, so there is nothing to compare."])
        return
    (_, old), (_, new) = load_rows(old_file, patient), load_rows(MODEL_EXCEL, patient)
    lines, found_all, count = [title, "Rows are put together if they share important words. A person has to decide whether the meaning is the same."], 0, 0

    def text(row: dict) -> str:
        return "; ".join(f"{k}: {v}" for k, v in row["facts"].items() if not v.startswith("not mentioned"))

    def main_words(row: dict) -> set[str]:
        return stems(next(iter(row["facts"].values()), ""))

    for name in dict.fromkeys(row["sheet"] for row in old + new):
        mine, theirs = [r for r in new if r["sheet"] == name], [r for r in old if r["sheet"] == name]
        lines += ["", f"--- {name}: {len(theirs)} earlier, {len(mine)} now"]
        left = list(mine)
        for row in theirs:
            count += 1
            same = max(left, key=lambda r: len(main_words(r) & main_words(row)), default=None)
            if same is None or not main_words(same) & main_words(row):
                lines.append(f"MISSING NOW  {text(row)} (line {row['lines']})")
                continue
            left.remove(same)
            found_all += 1
            lines += [f"earlier      {text(row)} (line {row['lines']})", f"now          {text(same)} (line {same['lines']})"]
        lines += [f"ONLY NOW     {text(row)} (line {row['lines']})" for row in left]
    lines.insert(2, f"{found_all} of {count} earlier rows have a similar row now.")
    note("6_comparison", lines)
    print(lines[2])


if __name__ == "__main__":
    main()

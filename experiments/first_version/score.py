"""Score a predictions file with the official MEDIQA-OE scorer.

Usage: python score.py predictions.json [--split dev|test|train]

predictions.json maps each conversation id to its list of orders:
{"<id>": [{"order_type": ..., "description": ..., "reason": ..., "provenance": [12, 13]}]}
"""

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

# Both are pinned so every team is scored by the same code against the same answers.
SCORER_COMMIT = "34162722f1cd3a67eeb83cab14be260672e2be15"
DATASET_REVISION = "aa3bd0ce09a5194b3c5b3fafab9f6d3070441a2f"

SCORER_URL = f"https://github.com/jpcorb20/mediqa-oe/archive/{SCORER_COMMIT}.tar.gz"
GOLD_URL = f"https://huggingface.co/datasets/microsoft/SIMORD/resolve/{DATASET_REVISION}/data/{{split}}.json"
CACHE = Path(__file__).resolve().parent / ".cache"

ORDER_TYPES = {"medication", "lab", "followup", "imaging"}
# The leaderboard score is the mean of these four; the scorer itself only reports the parts.
PARTS = {
    "description": "description_Rouge1_f1",
    "reason": "reason_Rouge1_f1",
    "type": "order_type_Strict_f1",
    "provenance": "provenance_MultiLabel_f1",
}


def scorer_dir() -> Path:
    target = CACHE / f"mediqa-oe-{SCORER_COMMIT[:12]}"
    if not target.exists():
        prefix = f"mediqa-oe-{SCORER_COMMIT}/evaluation/"
        with urllib.request.urlopen(SCORER_URL) as response:
            download = io.BytesIO(response.read())
        staging = Path(tempfile.mkdtemp(dir=CACHE))
        with tarfile.open(fileobj=download, mode="r:gz") as archive:
            for member in archive.getmembers():
                source = archive.extractfile(member)  # None for folders and links
                if source is not None and member.name.startswith(prefix):
                    path = staging / member.name[len(prefix) :]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(source.read())
        # Renamed only once complete, so an interrupted download is never mistaken for the scorer.
        staging.rename(target)
    return target


def gold_orders(split: str) -> dict:
    path = CACHE / f"gold-{DATASET_REVISION[:12]}-{split}.json"
    if not path.exists():
        with urllib.request.urlopen(GOLD_URL.format(split=split)) as response:
            path.write_bytes(response.read())
    return {
        item["id"]: item["expected_orders"] for item in json.loads(path.read_text())
    }


def is_scorable(orders) -> bool:
    """True if the official scorer can read this conversation's orders without crashing."""
    if not isinstance(orders, list):
        return False
    for order in orders:
        if not isinstance(order, dict) or not isinstance(
            order.get("order_type", ""), str
        ):
            return False
        provenance = order.get("provenance")
        if provenance is not None and not isinstance(provenance, list):
            return False
    return True


def is_ignored(order: dict) -> bool:
    """Mirrors the official scorer, which silently drops these orders."""
    return (
        not order.get("description")
        or order.get("order_type", "").lower() not in ORDER_TYPES
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Score a predictions file with the official MEDIQA-OE scorer."
    )
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--split", choices=["dev", "test", "train"], default="dev")
    args = parser.parse_args()

    predictions = json.loads(args.predictions.read_text())
    if not isinstance(predictions, dict):
        sys.exit(
            "Error: the predictions file must be a JSON object mapping conversation ids to lists of orders."
        )

    CACHE.mkdir(exist_ok=True)
    gold = gold_orders(args.split)
    scorer = scorer_dir()

    missing = [i for i in gold if i not in predictions]
    broken = [i for i in gold if i in predictions and not is_scorable(predictions[i])]
    unknown = [i for i in predictions if i not in gold]
    cleaned = {i: [] if i in missing or i in broken else predictions[i] for i in gold}
    ignored = sum(is_ignored(order) for orders in cleaned.values() for order in orders)

    with tempfile.TemporaryDirectory() as tmp:
        truth_file, pred_file, out_dir = (
            Path(tmp, "truth.json"),
            Path(tmp, "pred.json"),
            Path(tmp, "out"),
        )
        truth_file.write_text(json.dumps(gold))
        pred_file.write_text(json.dumps(cleaned))
        run = subprocess.run(
            [
                sys.executable,
                "evaluate_oe.py",
                "-t",
                str(truth_file),
                "-p",
                str(pred_file),
                "-o",
                str(out_dir),
            ],
            check=False,  # a failure is reported below with the scorer's own error text
            cwd=scorer,  # the scorer imports its own modules relative to this folder
            # The scorer imports matplotlib, which builds a font cache on first use (slow).
            # Keeping it here makes later runs fast and leaves the home folder untouched.
            env={**os.environ, "MPLCONFIGDIR": str(CACHE / "matplotlib")},
            stdout=subprocess.DEVNULL,  # per-order debug prints
            stderr=subprocess.PIPE,
            text=True,
        )
        if run.returncode != 0:
            sys.exit(f"Error: the official scorer failed.\n{run.stderr}")
        scores = json.loads((out_dir / "scores.json").read_text())

    parts = {name: 100 * scores[key] for name, key in PARTS.items()}
    detail = " · ".join(f"{name} {value:.1f}" for name, value in parts.items())
    print(
        f"Score on {args.split}: {sum(parts.values()) / len(parts):.1f} / 100  ({detail})"
    )
    print(
        f"Order match: {100 * scores['description_Match_f1']:.1f} / 100 (lower means missed or extra orders)"
    )

    warnings = []
    if missing:
        warnings.append(
            f"{len(missing)} conversations missing, counted as empty (e.g. {missing[0]})"
        )
    if broken:
        warnings.append(
            f"{len(broken)} conversations in the wrong format, counted as empty (e.g. {broken[0]})"
        )
    if unknown:
        warnings.append(
            f"{len(unknown)} unknown conversation ids skipped (e.g. {unknown[0]})"
        )
    if ignored:
        warnings.append(
            f"{ignored} orders ignored by the scorer (invalid order_type or empty description)"
        )
    if warnings:
        print("Warning: " + "; ".join(warnings) + ".", file=sys.stderr)


if __name__ == "__main__":
    main()

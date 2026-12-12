"""Split the output of mediqa-oe's process_data.py into train.json, dev.json and test.json, and check it.

Usage: python scripts/split_data.py <mediqa-oe/data> <output folder>

Each output file is a list of conversations:
{"id": ..., "transcript": [{"turn_id": 1, "speaker": "DOCTOR", "transcript": ...}], "expected_orders": [...]}

test.json never contains expected_orders, so the final-test labels cannot leak into development.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

# split: (file written by process_data.py, number of conversations according to the README)
SPLITS = {
    "train": ("orders_data_transcript.json", 63),
    "dev": ("orders_data_transcript.json", 100),
    "test": ("test_transcript.json", 100),
}


def load_split(source: Path, split: str) -> list[dict]:
    filename, expected_count = SPLITS[split]
    data = json.loads((source / filename).read_text(encoding="utf-8"))
    if split not in data:
        sys.exit(f"Error: no '{split}' in {filename}, it has: {', '.join(data)}")

    conversations = data[split]
    if len(conversations) != expected_count:
        sys.exit(
            f"Error: {split} has {len(conversations)} conversations, expected {expected_count}."
        )
    missing = [c["id"] for c in conversations if not c.get("transcript")]
    if missing:
        sys.exit(
            f"Error: {len(missing)} {split} conversations have no transcript (e.g. {missing[0]}). "
            "A download probably failed, see the messages above."
        )
    if split == "test":
        for conversation in conversations:
            conversation.pop("expected_orders", None)
    return conversations


def describe(split: str, conversations: list[dict]) -> None:
    lines = [len(c["transcript"]) for c in conversations]
    print(
        f"{split}: {len(conversations)} conversations, "
        f"{sum(lines) / len(lines):.0f} lines on average, {max(lines)} at most"
    )
    if split == "test":
        return

    orders = [order for c in conversations for order in c["expected_orders"]]
    types = Counter(order["order_type"] for order in orders)
    print(
        f"  {len(orders)} orders: "
        + ", ".join(f"{name} {count}" for name, count in types.most_common())
    )

    # Provenance must point at existing lines, otherwise the sentence numbering is off.
    bad = [
        c["id"]
        for c in conversations
        if {n for order in c["expected_orders"] for n in order.get("provenance") or []}
        - {turn["turn_id"] for turn in c["transcript"]}
    ]
    if bad:
        print(
            f"  Warning: {len(bad)} conversations cite lines that do not exist (e.g. {bad[0]})"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Split and check the conversations.")
    parser.add_argument("source", type=Path, help="data folder of mediqa-oe")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    splits = {split: load_split(args.source, split) for split in SPLITS}

    args.output.mkdir(parents=True, exist_ok=True)
    for split, conversations in splits.items():
        path = args.output / f"{split}.json"
        path.write_text(
            json.dumps(conversations, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        describe(split, conversations)


if __name__ == "__main__":
    main()

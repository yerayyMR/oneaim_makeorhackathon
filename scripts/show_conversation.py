"""Print one conversation and its reference orders as readable text.

Usage, from any folder: python3 <repository>/scripts/show_conversation.py [number] [--split train|dev]

Lines that support an order are marked with ">". Needs only Python 3, no extra packages. The final-test
conversations are left out on purpose: nobody should read them during development.
"""

import argparse
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
SPLITS = ["train", "dev"]


def load_conversations(split):
    path = DATA / (split + ".json")
    if not path.exists():
        sys.exit("Error: {} not found.".format(path))
    return json.loads(path.read_text(encoding="utf-8"))


def format_conversation(conversations, number, split):
    """The conversation with this number (1 is the first) and its orders, as text."""
    conversation = conversations[number - 1]
    orders = conversation["expected_orders"]
    cited = {line for order in orders for line in order.get("provenance") or []}

    text = [
        "Conversation {} of {} in {} ({})".format(
            number, len(conversations), split, conversation["id"]
        ),
        "",
    ]
    for turn in conversation["transcript"]:
        mark = ">" if turn["turn_id"] in cited else " "
        text.append(
            "{} {:>4}  {:<8} {}".format(
                mark, turn["turn_id"], turn["speaker"], turn["transcript"]
            )
        )

    text += ["", "Reference orders: {}".format(len(orders))]
    for i, order in enumerate(orders, start=1):
        lines = ", ".join(str(n) for n in order.get("provenance") or [])
        text += [
            "",
            "{}. {}".format(i, order["description"]),
            "   type:   {}".format(order["order_type"]),
            "   reason: {}".format(order.get("reason") or "(not stated)"),
            "   lines:  {}".format(lines or "(none)"),
        ]
    return "\n".join(text)


def main():
    parser = argparse.ArgumentParser(
        description="Print one conversation and its reference orders."
    )
    parser.add_argument(
        "number", type=int, nargs="?", default=1, help="1 is the first (default)"
    )
    parser.add_argument("--split", choices=SPLITS, default="train")
    args = parser.parse_args()

    conversations = load_conversations(args.split)
    if not 1 <= args.number <= len(conversations):
        sys.exit(
            "Error: choose a number from 1 to {} for {}.".format(
                len(conversations), args.split
            )
        )
    print(format_conversation(conversations, args.number, args.split))


if __name__ == "__main__":
    main()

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


def main():
    parser = argparse.ArgumentParser(
        description="Print one conversation and its reference orders."
    )
    parser.add_argument(
        "number", type=int, nargs="?", default=1, help="1 is the first (default)"
    )
    parser.add_argument("--split", choices=["train", "dev"], default="train")
    args = parser.parse_args()

    path = DATA / (args.split + ".json")
    if not path.exists():
        sys.exit("Error: {} not found.".format(path))
    conversations = json.loads(path.read_text(encoding="utf-8"))
    if not 1 <= args.number <= len(conversations):
        sys.exit(
            "Error: choose a number from 1 to {} for {}.".format(
                len(conversations), args.split
            )
        )

    conversation = conversations[args.number - 1]
    orders = conversation["expected_orders"]
    cited = {line for order in orders for line in order.get("provenance") or []}

    print(
        "Conversation {} of {} in {} ({})\n".format(
            args.number, len(conversations), args.split, conversation["id"]
        )
    )
    for turn in conversation["transcript"]:
        mark = ">" if turn["turn_id"] in cited else " "
        print(
            "{} {:>4}  {:<8} {}".format(
                mark, turn["turn_id"], turn["speaker"], turn["transcript"]
            )
        )

    print("\nReference orders: {}".format(len(orders)))
    for i, order in enumerate(orders, start=1):
        lines = ", ".join(str(n) for n in order.get("provenance") or [])
        print("\n{}. {}".format(i, order["description"]))
        print("   type:   {}".format(order["order_type"]))
        print("   reason: {}".format(order.get("reason") or "(not stated)"))
        print("   lines:  {}".format(lines or "(none)"))


if __name__ == "__main__":
    main()

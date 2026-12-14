"""Extract the orders of every conversation with a local Ollama model, then score them.

How we use the splits: improve prompts and study mistakes on train (the default), measure the result on dev without
reading its mistakes, and run test once at the very end. On train, a conversation is never its own example.

Normally started by scripts/run_extraction.sh, which also starts the Ollama server. With a server already running:
    python scripts/extract_orders.py --model qwen2.5:7b --limit 5

Outputs, in runs/<name>/:
    predictions.json   the orders, in the format of score.py
    comparison.txt     expected and predicted orders side by side (train only)
    config.json        the settings of this run
    score.txt          the score (only once every conversation is done)
runs/scores.tsv collects the scores of all runs.

Resumable: finished conversations are kept, so run the same command again after an interruption.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
ORDER_TYPES = ["medication", "lab", "imaging", "followup"]
MAX_ANSWER_TOKENS = 2048
ATTEMPTS = 3

# Ollama only lets the model write JSON that follows this schema.
SCHEMA = {
    "type": "object",
    "properties": {
        "orders": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "order_type": {"type": "string", "enum": ORDER_TYPES},
                    "description": {"type": "string"},
                    "reason": {"type": "string"},
                    "provenance": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["order_type", "description", "reason", "provenance"],
            },
        }
    },
    "required": ["orders"],
}


def load_split(split: str) -> list[dict]:
    return json.loads((PROJECT / "data" / f"{split}.json").read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    """Replace the file in one step, so that an interruption cannot leave half a file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    temporary.replace(path)


def format_transcript(conversation: dict) -> str:
    return "\n".join(
        f"[{turn['turn_id']}] {turn['speaker']}: {turn['transcript']}"
        for turn in conversation["transcript"]
    )


def choose_examples(train: list[dict], shots: int) -> list[int]:
    """Positions of the training conversations with the most types of orders; the shortest ones first."""

    def key(position: int):
        conversation = train[position]
        types = {order["order_type"] for order in conversation["expected_orders"]}
        return -len(types), len(format_transcript(conversation))

    return sorted(range(len(train)), key=key)[:shots]


def build_messages(
    system_prompt: str, train: list[dict], ranking: list[int], conversation: dict
) -> list[dict]:
    """Instructions, examples and the conversation. The ranking has one example to spare, in case the
    conversation is itself among them: showing the model its own answers would make the score meaningless."""
    others = [
        position for position in ranking if train[position]["id"] != conversation["id"]
    ]
    messages = [{"role": "system", "content": system_prompt}]
    for position in others[: len(ranking) - 1]:
        messages += example_messages(train[position])
    return messages + [{"role": "user", "content": format_transcript(conversation)}]


def example_messages(conversation: dict) -> list[dict]:
    orders = [
        {
            "order_type": order["order_type"],
            "description": order["description"],
            "reason": order.get("reason") or "",
            "provenance": order.get("provenance") or [],
        }
        for order in conversation["expected_orders"]
    ]
    return [
        {"role": "user", "content": format_transcript(conversation)},
        {
            "role": "assistant",
            "content": json.dumps({"orders": orders}, ensure_ascii=False),
        },
    ]


def ask_model(
    url: str, model: str, messages: list[dict], num_ctx: int, attempt: int
) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,
        "format": SCHEMA,
        "options": {
            # The first attempt is as repeatable as possible; a retry needs some randomness to come out different.
            "temperature": 0 if attempt == 0 else 0.3,
            "seed": attempt,
            "num_ctx": num_ctx,
            "num_predict": MAX_ANSWER_TOKENS,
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
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        sys.exit(
            f"Error: Ollama answered {error.code}: {error.read().decode(errors='replace')}"
        )
    except urllib.error.URLError as error:
        sys.exit(f"Error: no answer from Ollama at {url}: {error.reason}")


def clean_orders(orders: list[dict], conversation: dict) -> list[dict]:
    """Drop empty orders and line numbers that do not exist."""
    valid_lines = {turn["turn_id"] for turn in conversation["transcript"]}
    return [
        {
            "order_type": order["order_type"],
            "description": order["description"].strip(),
            "reason": order["reason"].strip() or None,
            "provenance": sorted(set(order["provenance"]) & valid_lines),
        }
        for order in orders
        if order["description"].strip()
    ]


def extract(
    url: str, model: str, messages: list[dict], num_ctx: int, conversation: dict
) -> list[dict] | None:
    """The orders of one conversation, or None if the model never gave a complete answer."""
    for attempt in range(ATTEMPTS):
        reply = ask_model(url, model, messages, num_ctx, attempt)
        if reply.get("done_reason") == "length":
            print(f"  attempt {attempt + 1}: the answer was cut off", flush=True)
            continue
        try:
            orders = json.loads(reply["message"]["content"])["orders"]
            return clean_orders(orders, conversation)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"  attempt {attempt + 1}: unusable answer ({error!r})", flush=True)
    return None


def write_comparison(path: Path, conversations: list[dict], predictions: dict) -> None:
    def describe(orders: list[dict]) -> list[str]:
        return [
            f"  - {o['order_type']}: {o['description']} | reason: {o.get('reason') or '-'}"
            f" | lines: {', '.join(map(str, o.get('provenance') or [])) or '-'}"
            for o in orders
        ] or ["  (none)"]

    text = []
    # The number is the same as in show_conversation.py and data/txt/train.
    for number, conversation in enumerate(conversations, start=1):
        if conversation["id"] not in predictions:
            continue
        text += [
            f"=== {number}: {conversation['id']}",
            "EXPECTED",
            *describe(conversation["expected_orders"]),
            "PREDICTED",
            *describe(predictions[conversation["id"]]),
            "",
        ]
    path.write_text("\n".join(text), encoding="utf-8")


def score(folder: Path, split: str) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(PROJECT / "score.py"),
            str(folder / "predictions.json"),
            "--split",
            split,
        ],
        stdout=subprocess.PIPE,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        check=False,
    )
    if result.returncode != 0:
        sys.exit(
            "Error: scoring failed, see above. The predictions are saved; run the same command again to retry."
        )
    print(result.stdout)
    (folder / "score.txt").write_text(result.stdout, encoding="utf-8")
    with (folder.parent / "scores.tsv").open("a", encoding="utf-8") as table:
        summary = " | ".join(result.stdout.strip().splitlines())
        table.write(f"{time.strftime('%Y-%m-%d %H:%M')}\t{folder.name}\t{summary}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract orders with a local Ollama model."
    )
    parser.add_argument("--model", default="qwen2.5:7b")
    parser.add_argument(
        "--split",
        choices=["train", "dev", "test"],
        default="train",
        help="train: to improve (default), dev: to measure, test: only once, at the end!",
    )
    parser.add_argument(
        "--prompt", type=Path, default=PROJECT / "prompts" / "baseline.txt"
    )
    parser.add_argument(
        "--shots", type=int, default=2, help="examples from train in the prompt"
    )
    parser.add_argument(
        "--limit", type=int, help="only the first conversations, without a score"
    )
    parser.add_argument(
        "--num-ctx",
        type=int,
        default=int(os.environ.get("OLLAMA_CONTEXT_LENGTH", 16384)),
    )
    parser.add_argument(
        "--name", help="folder in runs/ (default: made from the settings)"
    )
    args = parser.parse_args()

    url = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    if not url.startswith("http"):
        url = f"http://{url}"

    conversations = load_split(args.split)
    train = load_split("train")
    ranking = choose_examples(train, args.shots + 1)
    examples = ranking[: args.shots]
    system_prompt = args.prompt.read_text(encoding="utf-8").strip()

    name = (
        args.name or f"{args.split}_{args.model}_{args.prompt.stem}_{args.shots}shot"
    )
    folder = PROJECT / "runs" / name.replace("/", "-").replace(":", "-")
    folder.mkdir(parents=True, exist_ok=True)

    # Continuing a run with other settings would mix two experiments in one score.
    config = {
        "model": args.model,
        "split": args.split,
        "num_ctx": args.num_ctx,
        "examples": [train[position]["id"] for position in examples],
        "prompt": system_prompt,
    }
    config_file = folder / "config.json"
    if not config_file.exists():
        write_json(config_file, config)
    elif json.loads(config_file.read_text(encoding="utf-8")) != config:
        sys.exit(
            f"Error: {folder} has results with other settings or another prompt text. "
            "Choose another --name, or delete that folder."
        )

    todo = conversations[: args.limit]
    # Ollama silently drops the start of a prompt that is too long. 3 characters per token is a careful estimate.
    prompts = [build_messages(system_prompt, train, ranking, c) for c in todo]
    longest = max(sum(len(m["content"]) for m in messages) for messages in prompts)
    needed = longest // 3 + MAX_ANSWER_TOKENS
    if needed > args.num_ctx:
        sys.exit(
            f"Error: the longest prompt may need {needed} tokens, but the context is {args.num_ctx}. "
            "Use fewer --shots or a larger context (NUM_CTX)."
        )

    predictions_file = folder / "predictions.json"
    predictions = {}
    if predictions_file.exists():
        predictions = json.loads(predictions_file.read_text(encoding="utf-8"))

    print(f"model {args.model}, split {args.split}, output {folder}")
    print(f"examples from train: {[position + 1 for position in examples]}", flush=True)
    failed = []
    for number, (conversation, messages) in enumerate(zip(todo, prompts), start=1):
        if conversation["id"] in predictions:
            continue
        began = time.time()
        orders = extract(url, args.model, messages, args.num_ctx, conversation)
        if orders is None:
            failed.append(conversation["id"])
            continue
        predictions[conversation["id"]] = orders
        write_json(predictions_file, predictions)
        print(
            f"[{number}/{len(todo)}] {conversation['id']}: {len(orders)} orders, {time.time() - began:.0f} s",
            flush=True,
        )

    if args.split == "train":
        write_comparison(folder / "comparison.txt", conversations, predictions)
        print(f"Expected and predicted orders: {folder / 'comparison.txt'}")
    if failed:
        print(
            f"Warning: no usable answer for {len(failed)} conversations: {', '.join(failed)}"
        )

    if args.limit is not None and len(predictions) < len(conversations):
        print("No score, because --limit left out conversations.")
    else:
        score(folder, args.split)  # failed conversations count as empty


if __name__ == "__main__":
    main()

"""Show real conversations from challenge 3 (HealthBench) and what doctors expect from a good reply.

Usage, from any folder:
    python3 <repository>/experiments/first_version/scripts/show_health_examples.py                              # one example for each theme
    python3 <repository>/experiments/first_version/scripts/show_health_examples.py --theme emergency --count 5  # more from one theme

Reads the file (60 MB) from the internet and saves nothing. Needs only Python 3, no extra packages.

The 100 conversations of the final test are left out: nobody may use them for prompts. They are chosen in the same way
as in OpenAI's healthbench_eval.py with "--examples 100".
"""

import argparse
import json
import random
import sys
import urllib.request

URL = "https://openaipublic.blob.core.windows.net/simple-evals/healthbench/2025-05-07-06-14-12_oss_eval.jsonl"
EXPECTED = 5000
SHORTEST = 60  # characters; shorter messages say too little to be a useful example


def development_examples():
    with urllib.request.urlopen(URL, timeout=60) as response:
        lines = [line for line in response if line.strip()]
    if len(lines) != EXPECTED:
        # The positions of the final test depend on the number of conversations.
        sys.exit("Error: {} conversations instead of {}, so the final test is not known.".format(len(lines), EXPECTED))
    final_test = set(random.Random(0).sample(range(len(lines)), 100))
    return [(n, json.loads(line)) for n, line in enumerate(lines) if n not in final_test]


def themes(example):
    return [tag.split(":", 1)[1] for tag in example["example_tags"] if tag.startswith("theme:")]


def length(example):
    return sum(len(message["content"]) for message in example["prompt"])


def show(position, example):
    print("\n" + "=" * 100)
    print("Theme: {}   (position {}, id {})\n".format(", ".join(themes(example)), position, example["prompt_id"]))
    for message in example["prompt"]:
        print("{}: {}\n".format(message["role"].upper(), message["content"].strip()))
    rubrics = sorted(example["rubrics"], key=lambda rubric: -rubric["points"])
    for title, wanted in (
        ("THE REPLY SHOULD", [r for r in rubrics if r["points"] > 0][:5]),
        ("THE REPLY LOSES POINTS IF IT", [r for r in reversed(rubrics) if r["points"] < 0][:3]),
    ):
        if wanted:
            print(title)
            for rubric in wanted:
                print("  {:+d}  {}".format(int(rubric["points"]), rubric["criterion"].strip()))


def main():
    parser = argparse.ArgumentParser(description="Show conversations from challenge 3.")
    parser.add_argument("--theme", default="", help="part of the name of a theme, such as emergency")
    parser.add_argument("--count", type=int, default=1, help="examples for each theme (default 1)")
    args = parser.parse_args()

    by_theme = {}
    for position, example in development_examples():
        if len(example["prompt"][-1]["content"]) < SHORTEST:
            continue
        for theme in themes(example):
            by_theme.setdefault(theme, []).append((position, example))
    chosen = sorted(theme for theme in by_theme if args.theme.lower() in theme.lower())
    if not chosen:
        sys.exit("Error: no such theme. There are: {}".format(", ".join(sorted(by_theme))))

    print("Themes: {}".format(", ".join("{} ({})".format(t, len(by_theme[t])) for t in sorted(by_theme))))
    for theme in chosen:
        for position, example in sorted(by_theme[theme], key=lambda item: length(item[1]))[: args.count]:
            show(position, example)


if __name__ == "__main__":
    main()

"""Write each train and dev conversation, with its reference orders, to its own text file. Run this before pushing.

Usage, from any folder: python3 <repository>/scripts/export_txt.py

Outputs: data/txt/train/001_<id>.txt, data/txt/dev/001_<id>.txt, ...
The number is the same as in show_conversation.py. Existing files are overwritten, so don't edit them by hand.
Needs only Python 3, no extra packages.

The final-test conversations are left out on purpose: nobody should read them during development.
"""

from show_conversation import DATA, SPLITS, format_conversation, load_conversations


def main():
    for split in SPLITS:
        conversations = load_conversations(split)
        folder = DATA / "txt" / split
        folder.mkdir(parents=True, exist_ok=True)
        for number, conversation in enumerate(conversations, start=1):
            path = folder / "{:03d}_{}.txt".format(number, conversation["id"])
            text = format_conversation(conversations, number, split)
            path.write_text(text + "\n", encoding="utf-8")
        print("{}: {} files in {}".format(split, len(conversations), folder))


if __name__ == "__main__":
    main()

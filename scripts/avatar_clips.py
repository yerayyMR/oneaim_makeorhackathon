"""Keep the list of the avatar's clips: which texts need a clip, and which clips are ready.

The website only plays clips that were made in advance, because the moving mouth takes about 6 seconds for each second
of video. There is one clip for each fixed message and one for each row of the patient's record. The texts are in
prompts/avatar_messages.json and web/clip_text_<patient>.json. A person must check them.

Used by scripts/run_avatar_clips.sh. Output: runs/avatar/<patient>/clips/, with index.json
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from avatar_common import EXCEL, MESSAGES, PROJECT, load_rows

NOT_A_CLIP = {"goodbye"}  # only used in the explainer video


def clip_name(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")


def clip_texts(patient: str) -> dict[str, str]:
    texts = json.loads((PROJECT / "web" / f"clip_text_{patient}.json").read_text(encoding="utf-8"))
    _, rows = load_rows(EXCEL, patient)
    needed = {row["id"] for row in rows} | {"Visit 1"}
    if needed != set(texts):
        sys.exit(f"Error: clip_text_{patient}.json does not match the Excel rows: {sorted(needed ^ set(texts))}")
    return {key: text for key, text in MESSAGES.items() if key not in NOT_A_CLIP} | texts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["todo", "finish"])
    parser.add_argument("--patient", required=True)
    parser.add_argument("--look", required=True, help="face and speaker; another look makes all clips again")
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()

    folder = PROJECT / "runs" / "avatar" / args.patient / "clips"
    index_file = folder / "index.json"
    texts = clip_texts(args.patient)
    index = json.loads(index_file.read_text(encoding="utf-8")) if index_file.exists() else {}
    ready = {
        key for key, text in texts.items()
        if index.get(key, {}).get("text") == text
        and index[key]["look"] == args.look
        and (folder / index[key]["file"]).exists()
    }  # fmt: skip
    todo = {key: text for key, text in texts.items() if key not in ready}

    if args.step == "todo":
        names = {clip_name(key): text for key, text in todo.items()}
        (args.work / "texts.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
        tasks = [
            f'task_{n}:\n  video_path: "{args.work}/face.png"\n  audio_path: "{args.work}/{name}.wav"\n  result_name: "{name}.mp4"\n'
            for n, name in enumerate(names)
        ]
        (args.work / "config.yaml").write_text("".join(tasks), encoding="utf-8")
        print(f"{len(texts)} clips, {len(todo)} to make", file=sys.stderr)
        print(len(todo))
        return

    folder.mkdir(parents=True, exist_ok=True)
    missing = []
    for key, text in todo.items():
        name = f"{clip_name(key)}.mp4"
        if not (args.work / "final" / name).exists():
            missing.append(key)
            continue
        shutil.copyfile(args.work / "final" / name, folder / name)
        index[key] = {"text": text, "file": name, "look": args.look}
    index = {key: index[key] for key in texts if key in index}
    index_file.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    if missing:
        sys.exit(f"Error: no clip for {', '.join(missing)}. Submit the same job again to make only these.")
    print(f"All {len(texts)} clips are ready in {folder}")


if __name__ == "__main__":
    main()

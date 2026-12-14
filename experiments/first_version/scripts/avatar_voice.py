"""Make the voice of an explainer video with Qwen3-TTS, and the face of a person who does not exist with SDXL.

Started by scripts/run_avatar_video.sh and scripts/run_avatar_clips.sh, in the environment "voice" of
final/install/setup_avatar.sh. With --clips, it makes one sound file for each text of a list instead of one for a video.

Input:  <folder>/video_text.txt, one sentence per line, checked by a person
Output: <folder>/voice.wav, <folder>/captions.srt, and <faces>/face_1.png to face_4.png (only once)
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import soundfile
import torch

PAUSE = 0.45  # seconds between two sentences
FACE_PROMPT = (
    "studio portrait photo of a friendly man in his forties, short brown hair, plain dark blue sweater, looking "
    "straight into the camera, front view, head and shoulders, centered, closed mouth, relaxed neutral expression, "
    "soft even light, plain light grey background, sharp focus"
)
FACE_NEGATIVE = (
    "open mouth, teeth, smile, beard, glasses, hands, hat, side view, tilted head, doctor, white coat, stethoscope, "
    "text, watermark, painting, cartoon, deformed"
)


def make_faces(model: Path, folder: Path) -> None:
    if all((folder / f"face_{n}.png").exists() for n in range(1, 5)):
        print("faces: already there")
        return
    from diffusers import StableDiffusionXLPipeline

    folder.mkdir(parents=True, exist_ok=True)
    pipeline = StableDiffusionXLPipeline.from_pretrained(
        model, torch_dtype=torch.float16, variant="fp16", use_safetensors=True
    ).to("cuda")
    for number in range(1, 5):
        image = pipeline(
            FACE_PROMPT,
            negative_prompt=FACE_NEGATIVE,
            num_inference_steps=40,
            guidance_scale=6.0,
            generator=torch.Generator("cuda").manual_seed(number),
        ).images[0]
        image.save(folder / f"face_{number}.png")
    del pipeline
    torch.cuda.empty_cache()


def spoken(text: str) -> str:
    """How a sentence is pronounced. The captions keep the original."""
    for pattern, sound in (
        (r"0800 111 0 111", "zero eight hundred, one one one, zero, one one one"),
        (r"\b112\b", "one one two"),
        (r"\bA1c\b", "A one C"),
    ):
        text = re.sub(pattern, sound, text)
    return text


def timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def load_voice(model_folder: Path):
    from qwen_tts import Qwen3TTSModel

    return Qwen3TTSModel.from_pretrained(
        str(model_folder), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
    )


def say(model, speaker: str, sentence: str, seed: int) -> tuple[np.ndarray, int]:
    words = len(spoken(sentence).split())
    for attempt in range(5):
        torch.manual_seed(seed + 1000 * attempt)
        wavs, rate = model.generate_custom_voice(
            text=spoken(sentence),
            language="English",
            speaker=speaker,
            instruct="Speak calmly, clearly and kindly, a little slowly.",
        )
        wave = np.asarray(wavs[0], dtype=np.float32).squeeze()
        seconds = len(wave) / rate
        # A sentence that is far too short or too long usually has missing or repeated words.
        if 1.2 <= words / seconds <= 5:
            return wave, rate
        print(f"attempt {attempt + 1}: {words} words in {seconds:.1f} s, trying again: {sentence}")
    sys.exit(f"Error: no usable voice for: {sentence}")


def make_clips(model_folder: Path, speaker: str, texts: Path, folder: Path) -> None:
    """<folder>/<name>.wav for every {name: text} of a JSON file."""
    model = load_voice(model_folder)
    todo = json.loads(texts.read_text(encoding="utf-8"))
    for number, (name, text) in enumerate(todo.items(), start=1):
        parts = []
        for sentence in re.split(r"(?<=[.?!]) +", text):
            wave, rate = say(model, speaker, sentence, number)
            parts += [wave, np.zeros(int(0.3 * rate), dtype=np.float32)]
        soundfile.write(folder / f"{name}.wav", np.concatenate(parts), rate)
        print(f"[{number}/{len(todo)}] {sum(map(len, parts)) / rate:.1f} s: {name}", flush=True)


def make_voice(model_folder: Path, speaker: str, folder: Path) -> None:
    sentences = [
        line.strip()
        for line in (folder / "video_text.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    model = load_voice(model_folder)
    parts, captions, position = [], [], 0.0
    for number, sentence in enumerate(sentences, start=1):
        wave, rate = say(model, speaker, sentence, number)
        seconds = len(wave) / rate
        captions.append(
            f"{number}\n{timestamp(position)} --> {timestamp(position + seconds)}\n{sentence}\n"
        )
        parts += [wave, np.zeros(int(PAUSE * rate), dtype=np.float32)]
        position += sum(map(len, parts[-2:])) / rate
        print(f"[{number}/{len(sentences)}] {seconds:.1f} s: {sentence}", flush=True)
    soundfile.write(folder / "voice.wav", np.concatenate(parts), rate)
    (folder / "captions.srt").write_text("\n".join(captions), encoding="utf-8")
    print(f"voice: {position:.0f} s of speech")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--faces", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--speaker", default="Ryan", help="Ryan or Aiden for English")
    parser.add_argument("--clips", type=Path, help="JSON file with {name: text}")
    args = parser.parse_args()

    began = time.time()
    make_faces(args.models / "sdxl", args.faces)
    print(f"faces took {time.time() - began:.0f} s", flush=True)
    began = time.time()
    if args.clips:
        make_clips(args.models / "qwen3-tts", args.speaker, args.clips, args.folder)
    else:
        make_voice(args.models / "qwen3-tts", args.speaker, args.folder)
    print(f"voice took {time.time() - began:.0f} s")


if __name__ == "__main__":
    main()

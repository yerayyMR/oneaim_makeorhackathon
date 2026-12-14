"""Speak the same difficult news in several tones, to choose the most empathetic one by ear.

Started by scripts/submit_tone_samples.sh. The words are the same in every file, only the instruction for the voice changes.
Output: <folder>/tone_<number>_<name>_take<1 or 2>.wav and tones.txt, with the instruction of every tone
"""

import argparse
from pathlib import Path

import numpy as np
import soundfile
import torch
from avatar_voice_samples import GENTLE as SOFT
from avatar_voice_samples import REASSURING, VOICES, speak

NEWS = (
    "Your doctor thinks that your heart failure has got worse. That may be worrying to hear, and that's understandable.",
    "Living with depression can be hard, and you don't have to face it alone.",
)
COMFORT = (
    "Your chest x-ray was normal, and pneumonia was ruled out. Your doctor has made a plan, so let's go through it.",
    "Your doctor has given you a referral for talk therapy. There, you speak with a trained therapist about how you feel.",
)
BEFORE = (
    "Speak like a kind nurse who knows the patient well: warm, calm and conversational, at a normal, fluent pace. Caring and "
    "a little softer, without a smile in the voice, but not slow, sad or dramatic. Not like someone reading a text aloud."
)
CONCERNED = (
    "With audible sympathy and concern for the patient. The voice softens on the difficult words, and then becomes warm and "
    "comforting. Lively, human melody, natural pace."
)
CLOSE = (
    "Quiet, close and personal, like talking to a good friend who has just heard difficult news. Tender, soothing and "
    "slightly breathy, natural pace."
)
# name: the tone of the difficult news, the tone of the sentences after it
TONES = {
    "before": (BEFORE, BEFORE),
    "soft": (SOFT, SOFT),
    "concerned": (CONCERNED, CONCERNED),
    "close": (CLOSE, CLOSE),
    "soft_then_reassuring": (SOFT, REASSURING),
    "concerned_then_reassuring": (CONCERNED, REASSURING),
}
TAKES = 2


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--voice", choices=[v for v, (_, speaker, instruct, _) in VOICES.items() if speaker and instruct], default="A")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)

    from qwen_tts import Qwen3TTSModel

    name, speaker, _, label = VOICES[args.voice]
    model = Qwen3TTSModel.from_pretrained(
        str(args.models / name), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
    )
    report = [f"voice {args.voice}: {label}"]
    for number, (tone, (news_tone, comfort_tone)) in enumerate(TONES.items(), start=1):
        for take in range(1, TAKES + 1):
            waves = []
            for news, comfort in zip(NEWS, COMFORT):
                for text, instruct, silence in ((news, news_tone, 0.6), (comfort, comfort_tone, 1.2)):
                    wave, rate = speak(model, speaker, instruct, text, seed=take)
                    # The same loudness everywhere, because a louder file always seems better.
                    wave = wave * (0.07 / max(1e-4, float(np.sqrt((wave**2).mean()))))
                    waves += [wave, np.zeros(int(silence * rate), dtype=np.float32)]
            sound = np.clip(np.concatenate(waves), -1, 1)
            file = args.folder / f"tone_{number}_{tone}_take{take}.wav"
            soundfile.write(file, sound, rate)
            print(f"{file.name}: {len(sound) / rate:.0f} s", flush=True)
        report.append(f"\ntone {number}, {tone}\n  difficult news: {news_tone}\n  after it: {comfort_tone}")
    (args.folder / "tones.txt").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

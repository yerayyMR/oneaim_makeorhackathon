"""Speak the same short texts in German and Spanish with the voices A and B, to hear how strong their accent is.

Started by scripts/submit_language_samples.sh. Both voices are native English speakers, so the accent decides whether the
answers and videos can keep the same voice in all languages.
Output: <folder>/<language>_voice<letter>_take<1 or 2>.wav and texts.txt, with what every file should say

The voices speak some sentences twice as fast as others, which makes them hard to compare. So <folder>/same_speed has the same
files with the same speed and pitch in every sentence. With --only-speed, only this step is done. It needs ffmpeg, but no GPU.

With --calm, it speaks only Spanish with voice A, in several calmer tones, because it started with too much passion.
Output: <folder>/spanish_voiceA_<tone>_take<1 or 2>.wav, <folder>/same_speed and texts.txt
"""

import argparse
import gc
import re
from pathlib import Path

import numpy as np
import soundfile
import torch
from avatar_narration import change_speed
from avatar_voice_samples import GENTLE, VOICES, WARM

# The parts that must be understood: a dose, difficult news and the emergency number. "40" stays a number on purpose, because
# the live answers contain numbers too. 112 is written as it is spoken, like in avatar_voice.spoken().
TEXTS = {
    "German": [
        (WARM, "Guten Tag, Lawrence. Sie sind gekommen, weil Sie kurzatmig waren und Ihre Beine geschwollen waren."),
        (WARM, "Ihr neues Medikament heißt Lasix. Das ist eine Wassertablette. Sie nehmen 40 Milligramm, einmal am Tag."),
        (GENTLE, "Ihr Arzt geht davon aus, dass sich Ihre Herzschwäche verschlechtert hat. Das kann beunruhigend sein, und das ist verständlich."),
        (WARM, "Wenn Sie in Ruhe noch schlechter Luft bekommen, rufen Sie Ihren Arzt oder die eins eins zwei an, und gehen Sie in die Notaufnahme."),
    ],
    "Spanish": [
        (WARM, "Buenos días, Lawrence. Usted vino porque le faltaba el aire y tenía las piernas hinchadas."),
        (WARM, "Su nuevo medicamento se llama Lasix. Es una pastilla que ayuda a eliminar líquido. Usted toma 40 miligramos, una vez al día."),
        (GENTLE, "Su médico cree que su insuficiencia cardíaca ha empeorado. Puede ser preocupante oír esto, y es comprensible."),
        (WARM, "Si le falta más el aire estando en reposo, llame a su médico o al uno uno dos, y vaya a urgencias."),
    ],
}  # fmt: skip
# Calmer tones instead of WARM, and the temperature: lower means less variation. The voice model uses 0.9 itself.
CALM = (
    "Calm, quiet and even from the very first word, like a nurse who speaks softly to a patient. Friendly but restrained, with "
    "a steady, gentle melody. No excitement, no passion, no strong emphasis."
)
CALM_SPANISH = (
    "Hable con calma, con voz suave y tranquila desde la primera palabra, como una enfermera amable. Entonación natural y "
    "uniforme, sin entusiasmo, sin pasión y sin exagerar."
)
TONES = {
    "1_calm": (CALM, 0.9),
    "2_calm_steady": (CALM, 0.6),
    "3_spanish_instruction": (CALM_SPANISH, 0.9),
    "4_warm_steady": (WARM, 0.6),
}
LETTERS = ("A", "B")
TAKES = 2
SILENCE = 0.8  # seconds after each text
NUMBERS = {"German": "vierzig", "Spanish": "cuarenta"}  # how 40 is spoken
SPEED = {"German": 3.8, "Spanish": 4.3}  # syllables per second: the middle of the first samples
SLOWEST, FASTEST = 0.70, 1.45  # more than this sounds unnatural


def syllables(text: str, language: str) -> int:
    """About how many: groups of vowels. Letters do not work, because German words have more of them."""
    return len(re.findall(r"[aeiouyäöüáéíóú]+", text.lower().replace("40", NUMBERS[language])))


def cut(wave: np.ndarray, rate: int) -> list[np.ndarray]:
    """The spoken texts of a file, without the complete silence between them."""
    silent = np.diff(np.concatenate([[0], (wave == 0).astype(int), [0]]))
    parts, begin = [], 0
    for start, end in zip(np.flatnonzero(silent == 1), np.flatnonzero(silent == -1)):
        if end - start >= int(SILENCE * rate) - 1:
            loud = np.flatnonzero(np.abs(wave[begin:start]) > 0.01)
            edge = int(0.05 * rate)
            parts.append(wave[max(begin, begin + loud[0] - edge) : min(start, begin + loud[-1] + edge)])
            begin = end
    return parts


def same_speed(folder: Path) -> None:
    """Every sentence at the speed of its language. Spanish is normally spoken with more syllables per second."""
    (folder / "same_speed").mkdir(exist_ok=True)
    for language, texts in TEXTS.items():
        files = {}
        for file in sorted(folder.glob(f"{language.lower()}_voice*.wav")):
            wave, rate = soundfile.read(file, dtype="float32")
            files[file.name] = cut(wave, rate)
            if len(files[file.name]) != len(texts):
                raise SystemExit(f"Error: {file.name} has {len(files[file.name])} texts instead of {len(texts)}")
        if not files:
            continue
        count, target = [syllables(text, language) for _, text in texts], SPEED[language]
        print(f"{language}: {target:.1f} syllables per second")
        for name, parts in files.items():
            sound, speeds = [], []
            for n, part in zip(count, parts):
                before = n * rate / len(part)
                changed = change_speed(part, rate, float(np.clip(target / before, SLOWEST, FASTEST)))
                speeds.append(f"{before:.1f} -> {n * rate / len(changed):.1f}")
                sound += [changed, np.zeros(int(SILENCE * rate), dtype=np.float32)]
            soundfile.write(folder / "same_speed" / name, np.clip(np.concatenate(sound), -1, 1), rate)
            print(f"  {name:28} {', '.join(speeds)}", flush=True)


def record(model, speaker: str, language: str, texts: list[tuple[str, str]], take: int, file: Path, temperature: float = 0.9) -> str:
    """One file with all texts. Returns a line for the report."""
    parts = []
    for instruct, text in texts:
        torch.manual_seed(take)
        waves, rate = model.generate_custom_voice(
            text=text, language=language, speaker=speaker, instruct=instruct, temperature=temperature, subtalker_temperature=temperature
        )
        wave = np.asarray(waves[0], dtype=np.float32).squeeze()
        # The same loudness everywhere, because a louder file always seems better.
        wave = wave * (0.07 / max(1e-4, float(np.sqrt((wave**2).mean()))))
        parts += [wave, np.zeros(int(SILENCE * rate), dtype=np.float32)]
    sound = np.clip(np.concatenate(parts), -1, 1)
    soundfile.write(file, sound, rate)
    line = f"{file.name:45} {len(sound) / rate:4.0f} s"
    print(line, flush=True)
    return line


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--calm", action="store_true", help="only Spanish with voice A, in calmer tones")
    parser.add_argument("--only-speed", action="store_true", help="only bring the existing files to the same speed")
    args = parser.parse_args()
    if args.only_speed:
        same_speed(args.folder)
        return
    if args.models is None:
        parser.error("--models is missing")
    args.folder.mkdir(parents=True, exist_ok=True)

    from qwen_tts import Qwen3TTSModel

    report, model, loaded = [], None, None
    for letter in LETTERS[:1] if args.calm else LETTERS:
        name, speaker, _, label = VOICES[letter]
        if name != loaded:
            model = None
            gc.collect()
            torch.cuda.empty_cache()
            model = Qwen3TTSModel.from_pretrained(
                str(args.models / name), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
            )
            loaded = name
        report.append(f"voice {letter}: {label}")
        if args.calm:
            for tone, (instruct, temperature) in TONES.items():
                # The difficult news keeps its own compassionate tone.
                texts = [(GENTLE if old is GENTLE else instruct, text) for old, text in TEXTS["Spanish"]]
                report.append(f"\n{tone}, temperature {temperature}: {instruct}")
                for take in range(1, TAKES + 1):
                    file = args.folder / f"spanish_voice{letter}_{tone}_take{take}.wav"
                    report.append(record(model, speaker, "Spanish", texts, take, file, temperature))
            continue
        for language, texts in TEXTS.items():
            for take in range(1, TAKES + 1):
                file = args.folder / f"{language.lower()}_voice{letter}_take{take}.wav"
                report.append(record(model, speaker, language, texts, take, file))
    for language, texts in TEXTS.items():
        if language == "Spanish" or not args.calm:
            report += ["", f"{language}:", *(text for _, text in texts)]
    (args.folder / "texts.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    same_speed(args.folder)


if __name__ == "__main__":
    main()

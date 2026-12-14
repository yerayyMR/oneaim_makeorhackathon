"""Speak the same friendly text with five voices, to choose one, and make four new faces.

Started by scripts/run_live_test.sh. Output: <folder>/voice_A.wav to voice_E.wav, voices.txt and face_1.png to face_4.png
The text is spoken in one piece: sentence by sentence, as in the first video, every sentence starts with the same melody.
"""

import argparse
import gc
import time
from pathlib import Path

import numpy as np
import soundfile
import torch
from qwen_tts import Qwen3TTSModel

TEXT = (
    "Hello Lawrence, it's good to see you. You came in because you were short of breath, and your legs were swollen. "
    "Your doctor found that your heart failure has got worse. Your body is holding on to fluid, probably because of "
    "salty food. That's why you have a new medicine called Lasix: 40 milligrams, once a day. And at home, please weigh "
    "yourself every day. If your weight goes up, or doesn't go down, call your doctor."
)
WARM = (
    "Speak like a kind nurse who knows the patient well: warm, relaxed and conversational, with natural pauses and a "
    "gentle smile in the voice. Not like someone reading a text aloud."
)
# For difficult news, see "tone" in web/video_<patient>.json and prompts/avatar_feelings.json
GENTLE = (
    "Deeply compassionate, like a caring nurse who sits beside the patient's bed. A low, soft and warm voice, with a gently "
    "falling melody. The important words are spoken tenderly. Steady, natural pace."
)
# After a [pause] on such a slide: the explanation and the plan
REASSURING = (
    "Warm, reassuring and hopeful, like a caring nurse who gives a worried patient confidence. A soft, slightly brighter voice, "
    "natural pace."
)
VOICES = {
    "A": ("qwen3-tts", "Ryan", WARM, "large model, Ryan"),
    "B": ("qwen3-tts", "Aiden", WARM, "large model, Aiden"),
    "C": ("qwen3-tts-small", "Ryan", None, "small model, Ryan (for live answers)"),
    "D": ("qwen3-tts-design", None, f"A warm, friendly woman in her forties with a soft, calm voice. {WARM}", "designed voice, woman"),
    "E": ("qwen3-tts-design", None, f"A warm, friendly man in his fifties with a soft, deep voice. {WARM}", "designed voice, man"),
}  # fmt: skip
FACE = (
    "candid portrait photo of a friendly {person}, gentle closed-mouth smile, kind relaxed eyes, looking straight into "
    "the camera, front view, head and shoulders, centered, {clothes}, soft daylight, bright blurred living room "
    "background, natural skin, sharp focus"
)
FACES = {
    1: ("woman in her forties, shoulder-length brown hair", "light green sweater"),
    2: ("man in his forties, short brown hair", "light blue shirt"),
    3: ("woman in her fifties, short grey hair", "cream cardigan"),
    4: ("man in his fifties, short grey hair", "dark green sweater"),
}
NOT_IN_FACE = (
    "open mouth, teeth, frown, angry, stern, side view, tilted head, hands, hat, glasses, doctor, nurse, white coat, "
    "stethoscope, text, watermark, painting, cartoon, deformed"
)


def speak(model, speaker: str | None, instruct: str | None, text: str, seed: int = 1):
    torch.manual_seed(seed)
    if speaker is None:
        wavs, rate = model.generate_voice_design(text=text, language="English", instruct=instruct)
    else:
        wavs, rate = model.generate_custom_voice(text=text, language="English", speaker=speaker, instruct=instruct)
    return np.asarray(wavs[0], dtype=np.float32).squeeze(), rate


def make_voices(models: Path, folder: Path) -> None:
    report, model, loaded = [], None, None
    for letter, (name, speaker, instruct, label) in VOICES.items():
        if name != loaded:
            model = None
            gc.collect()
            torch.cuda.empty_cache()
            model = Qwen3TTSModel.from_pretrained(
                str(models / name), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
            )
            speak(model, speaker, instruct, "This is only a warm-up.")  # the first call is always slower
            loaded = name
        began = time.time()
        wave, rate = speak(model, speaker, instruct, TEXT)
        took, seconds = time.time() - began, len(wave) / rate
        soundfile.write(folder / f"voice_{letter}.wav", wave, rate)
        line = f"voice_{letter}  {label:40} {seconds:5.1f} s of speech in {took:5.1f} s = {seconds / took:.2f} x real time"
        report.append(line)
        print(line, flush=True)
    (folder / "voices.txt").write_text("\n".join(report) + "\n", encoding="utf-8")


def make_faces(models: Path, folder: Path) -> None:
    if all((folder / f"face_{n}.png").exists() for n in FACES):
        return
    from diffusers import StableDiffusionXLPipeline

    pipeline = StableDiffusionXLPipeline.from_pretrained(
        models / "sdxl", torch_dtype=torch.float16, variant="fp16", use_safetensors=True
    ).to("cuda")
    for number, (person, clothes) in FACES.items():
        pipeline(
            FACE.format(person=person, clothes=clothes),
            negative_prompt=NOT_IN_FACE,
            num_inference_steps=40,
            guidance_scale=6.0,
            generator=torch.Generator("cuda").manual_seed(number),
        ).images[0].save(folder / f"face_{number}.png")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--only-faces", action="store_true")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    make_faces(args.models, args.folder)
    if args.only_faces:
        return
    gc.collect()
    torch.cuda.empty_cache()
    make_voices(args.models, args.folder)


if __name__ == "__main__":
    main()

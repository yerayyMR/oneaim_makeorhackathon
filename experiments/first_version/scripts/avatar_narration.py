"""Speak the text of an explainer video in one natural piece per slide, and find out when each word is said.

Started by scripts/run_explainer.sh. Input: web/video_<patient>.json
Output: <folder>/voice.wav, timings.json (for avatar_slides.py) and captions.srt

The time of each word comes from a small speech recogniser (wav2vec2, which FlashHead needs anyway): we know the text,
so it only has to find where each letter is. It also shows when the voice leaves out or changes words.

Every slide has the same voice, tone and speed, also a diagnosis. So [pause] and "tone" in the text are ignored.

The voice speaks some sentences much slower or quieter than others. So at the end, the speed and the loudness of the
sentences are made the same, see even_out(). The pitch stays the same. This needs ffmpeg.
"""

import argparse
import difflib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile
import torch
from avatar_voice import spoken, timestamp
from avatar_voice_samples import VOICES, speak
from scipy.signal import resample_poly

PAUSE = 0.7  # seconds between two slides
TRIES = 6
SPEED = 13.5  # letters per second, the same for every sentence and every tone
FASTEST, SLOWEST = 1.5, 0.7  # more than this sounds unnatural
LOUDNESS = -22.0  # dB
GOOD = 0.80  # average certainty of the recogniser that is good enough to stop trying
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
        "eighteen nineteen").split()  # fmt: skip
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(number: int) -> list[str]:
    if number < 20:
        return [ONES[number]]
    if number < 100:
        return [TENS[number // 10 - 2]] + ([ONES[number % 10]] if number % 10 else [])
    for size, name in ((1000, "thousand"), (100, "hundred")):
        if number >= size:
            return number_words(number // size) + [name] + (number_words(number % size) if number % size else [])


def said(text: str) -> str:
    """How the voice says a text, with numbers such as 7.5 and 120/80."""
    text = re.sub(r"(\d),(\d{3})\b", r"\1\2", spoken(text))
    text = re.sub(r"(\d)\.(\d)", r"\1 point \2", text)
    text = re.sub(r"(\d)/(\d)", r"\1 over \2", text)
    return re.sub(r" ?%", " percent", re.sub(r"(\d) ?mg\b", r"\1 milligrams", text))


def words_of(text: str) -> tuple[list[str], list[int]]:
    """The spoken words in capital letters, and for each written word the position of its first spoken word."""
    result, first = [], []
    for written in text.split():
        first.append(len(result))
        for word in re.findall(r"[A-Za-z']+|\d+", said(re.sub(r"[-–]", " ", written))):
            result += [w.upper() for w in (number_words(int(word)) if word.isdigit() else [word])]
    return result, first


class Aligner:
    def __init__(self, folder: Path):
        from transformers import Wav2Vec2CTCTokenizer, Wav2Vec2ForCTC

        self.model = Wav2Vec2ForCTC.from_pretrained(folder).to("cuda").eval()
        self.letters = Wav2Vec2CTCTokenizer.from_pretrained(folder).get_vocab()
        self.blank = self.model.config.pad_token_id

    @torch.no_grad()
    def __call__(self, wave: np.ndarray, rate: int, words: list[str]) -> tuple[list[tuple[float, float]], list[float]]:
        """Start, end and certainty (0 to 1) of every word."""
        sound = resample_poly(wave, 16000, rate).astype(np.float32)
        sound = (sound - sound.mean()) / (sound.std() + 1e-7)
        logits = self.model(torch.from_numpy(sound)[None].to("cuda")).logits[0]
        scores = logits.float().log_softmax(-1).cpu().numpy()
        # What it hears without knowing the text, see stumbles()
        names = {number: letter for letter, number in self.letters.items()}
        heard = scores.argmax(-1)
        self.heard = "".join(names[n] for n, before in zip(heard, [-1, *heard]) if n not in (before, self.blank))
        text = "|".join(words)
        tokens = [self.letters[letter] for letter in text]

        # Viterbi over blank, letter, blank, letter, ..., blank
        states = np.full(2 * len(tokens) + 1, self.blank)
        states[1::2] = tokens
        count = len(states)
        may_skip = np.zeros(count, dtype=bool)  # from letter to next letter without a blank, if they differ
        may_skip[3::2] = states[3::2] != states[1:-2:2]
        best = np.full(count, -np.inf)
        best[:2] = scores[0, states[:2]]
        back = np.zeros((len(scores), count), dtype=np.int8)
        for t in range(1, len(scores)):
            one = np.concatenate([[-np.inf], best[:-1]])
            two = np.where(may_skip, np.concatenate([[-np.inf, -np.inf], best[:-2]]), -np.inf)
            options = np.stack([best, one, two])
            back[t] = options.argmax(0)
            best = options.max(0) + scores[t, states]
        state = count - 1 if best[-1] >= best[-2] else count - 2
        path = np.zeros(len(scores), dtype=int)
        for t in range(len(scores) - 1, -1, -1):
            path[t] = state
            state -= int(back[t, state])

        seconds = len(sound) / 16000 / len(scores)
        times, certain, position = [], [], 0
        for word in words:
            frames = np.flatnonzero((path >= 2 * position + 1) & (path <= 2 * (position + len(word)) - 1) & (path % 2 == 1))
            position += len(word) + 1
            if len(frames) == 0:
                times.append((times[-1][1],) * 2 if times else (0.0, 0.0))
                certain.append(0.0)
                continue
            times.append((frames[0] * seconds, (frames[-1] + 1) * seconds))
            certain.append(float(np.exp(scores[frames, states[path[frames]]]).mean()))
        return times, certain


def estimate(wave: np.ndarray, rate: int, words: list[str]) -> tuple[list[tuple[float, float]], list[float]]:
    """Without the recogniser: share the time by the length of the words."""
    ends = np.cumsum([len(word) + 1 for word in words]) / sum(len(word) + 1 for word in words) * len(wave) / rate
    # Far too short or too long usually means missing or repeated words.
    certainty = 1.0 if 1.5 <= len(words) / (len(wave) / rate) <= 4.5 else 0.5
    return list(zip([0.0, *ends[:-1]], ends)), [certainty] * len(words)


def find(words: list[str], phrase: str) -> int:
    """Position of the first written word of a phrase."""
    plain = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in words]
    wanted = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in phrase.split()]
    for start in range(len(plain) - len(wanted) + 1):
        if plain[start : start + len(wanted)] == wanted:
            return start
    sys.exit(f"Error: the words '{phrase}' of a point are not in its sentence")


def stumbles(heard: str, words: list[str], certain: list[float]) -> int:
    """About how many letters sound wrong, for example "you were stu-short of breath". Single wrong letters do not count."""
    heard, text = "".join(re.findall("[A-Z]", heard)), "".join(re.findall("[A-Z]", "".join(words)))
    wrong = 0
    for kind, a, b, c, d in difflib.SequenceMatcher(None, heard, text, autojunk=False).get_opcodes():
        if kind != "equal" and max(b - a, d - c) >= 3:
            wrong += max(b - a, d - c)
    return wrong + 3 * sum(len(word) > 2 and c < 0.4 for word, c in zip(words, certain))


def best_take(model, align, speaker: str | None, instruct: str | None, text: str) -> tuple[np.ndarray, int, list, list]:
    """Speak a text up to six times: sound, rate, times and certainty of the words.

    Keep the one with the fewest stumbles. If several are equal, the one whose sentences need the smallest change of speed.
    """
    words, _ = words_of(text)
    best = None
    for attempt in range(TRIES):
        wave, rate = speak(model, speaker, instruct, said(text), seed=attempt + 1)
        try:
            times, certain = align(wave, rate, words)
        except Exception as error:  # better estimated times than no video
            print(f"WARNING: could not find the words, using estimated times: {error!r}")
            times, certain = estimate(wave, rate, words)
        average = sum(certain) / len(certain)
        change = max((abs(np.log(SPEED / speed)) for *_, speed, long in speeds(text, times) if long), default=0.0)
        wrong = stumbles(align.heard, words, certain) if getattr(align, "heard", "") else 0
        print(f"  take {attempt + 1}: {wrong} letters sound wrong, certainty {average:.2f}, change of speed {np.exp(change):.2f}", flush=True)
        score = (average >= GOOD, -wrong, -change)
        if best is None or score > best[0]:
            best = (score, wave, times, certain)
        if average >= GOOD and not wrong and change < 0.2:
            break
    _, wave, times, certain = best
    return wave, rate, times, certain


def change_speed(wave: np.ndarray, rate: int, factor: float) -> np.ndarray:
    """Faster (above 1) or slower, with the same pitch."""
    if abs(factor - 1) < 0.02 or len(wave) < rate // 5:
        return wave
    command = ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-", "-af", f"atempo={factor:.4f}",
               "-f", "f32le", "-ar", str(rate), "-ac", "1", "-"]  # fmt: skip
    done = subprocess.run(command, input=wave.astype(np.float32).tobytes(), stdout=subprocess.PIPE, check=True)
    return np.frombuffer(done.stdout, dtype=np.float32).copy()


def sentences_of(text: str) -> list[tuple[int, int]]:
    """First and last spoken word of each sentence."""
    written = text.split()
    spoken_words, first = words_of(text)
    result, begin = [], 0
    for n, word in enumerate(written):
        if word[-1] in ".?!" or n == len(written) - 1:
            end = first[n + 1] if n + 1 < len(first) else len(spoken_words)
            if end > first[begin]:
                result.append((first[begin], end - 1))
            begin = n + 1
    return result


def speeds(text: str, times: list) -> list[tuple[int, int, float, bool]]:
    """For each sentence: first and last word, letters per second, and if it is long enough to measure that."""
    words, _ = words_of(text)
    return [
        (first, last, sum(map(len, words[first : last + 1])) / max(times[last][1] - times[first][0], 0.1), last - first >= 2)
        for first, last in sentences_of(text)
    ]


def even_out(pieces: list[dict], rate: int) -> None:
    """Give all sentences the same speed and loudness. Changes wave and times of each piece."""
    found = []
    for piece in pieces:
        for first, last, speed, long in speeds(piece["text"], piece["times"]):
            found.append({"piece": piece, "first": first, "last": last, "speed": speed, "long": long})
    for s in found:
        # One or two words are too short to measure their speed.
        s["factor"] = float(np.clip(SPEED / s["speed"], SLOWEST, FASTEST)) if s["long"] else 1.0
    for piece in pieces:
        mine = [s for s in found if s["piece"] is piece]
        wave, times = piece["wave"], piece["times"]
        # Cut in the middle of the silence between two sentences.
        cuts = [0.0] + [(times[a["last"]][1] + times[b["first"]][0]) / 2 for a, b in zip(mine, mine[1:])] + [len(wave) / rate]
        parts, new_times, position = [], list(times), 0.0
        for s, start, end in zip(mine, cuts, cuts[1:]):
            part = wave[int(start * rate) : int(end * rate)]
            changed = change_speed(part, rate, s["factor"])
            ratio = len(changed) / max(1, len(part))
            talking = changed[np.abs(changed) > 0.01]
            level = 20 * np.log10(np.sqrt((talking**2).mean())) if len(talking) else LOUDNESS
            changed = changed * 10 ** (np.clip(LOUDNESS - level, -6, 6) / 20)
            edge = min(len(changed) // 2, int(0.005 * rate))
            if edge:
                changed[:edge] *= np.linspace(0, 1, edge)
                changed[-edge:] *= np.linspace(1, 0, edge)
            for n in range(s["first"], s["last"] + 1):
                new_times[n] = tuple(position + (t - start) * ratio for t in times[n])
            parts.append(changed.astype(np.float32))
            position += len(changed) / rate
            print(f"  speed {s['speed']:4.1f} -> {s['speed'] * s['factor']:4.1f} letters per second", flush=True)
        piece["wave"], piece["times"] = np.concatenate(parts), new_times


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--voice", choices=list(VOICES), default="A")
    args = parser.parse_args()
    slides = json.loads(args.text.read_text(encoding="utf-8"))["slides"]
    for slide in slides:  # find mistakes in the text before the slow part
        slide["say"] = " ".join(slide["say"].replace("[pause]", " ").split())
        words_of(slide["say"])
        for point in slide["points"]:
            find(slide["say"].split(), point["at"])

    from qwen_tts import Qwen3TTSModel

    name, speaker, instruct, label = VOICES[args.voice]
    print(f"voice {args.voice}: {label}", flush=True)
    model = Qwen3TTSModel.from_pretrained(
        str(args.models / name), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
    )
    if (args.models / "wav2vec2" / "model.safetensors").exists():
        align = Aligner(args.models / "wav2vec2")
    else:
        print("WARNING: no speech recogniser, so the points appear at estimated times and nobody checks the words")
        align = estimate

    # A designed voice sounds a little different every time, so it has to speak the whole text at once.
    pieces = [slides] if speaker is None else [[slide] for slide in slides]
    sound, rate, position, captions, recorded = [], None, 0.4, [], []
    for piece in pieces:
        text = " ".join(slide["say"] for slide in piece)
        words, _ = words_of(text)
        wave, rate, times, certain = best_take(model, align, speaker, instruct, text)
        average = sum(certain) / len(certain)
        doubtful = [w for w, c in zip(words, certain) if c < 0.3]
        print(f"{piece[0]['title']}: {len(wave) / rate:.1f} s, certainty {average:.2f}"
              + (f", please listen to: {', '.join(doubtful)}" if doubtful else ""), flush=True)  # fmt: skip
        if average < 0.4:
            sys.exit("Error: the voice does not say this text. Try another VOICE.")

        recorded.append({"slides": piece, "text": text, "wave": wave, "times": times})

    if shutil.which("ffmpeg"):
        even_out(recorded, rate)
    else:
        print("WARNING: no ffmpeg, so the speed and the loudness of the sentences stay as they are")

    for piece in recorded:
        wave, times, piece = piece["wave"], piece["times"], piece["slides"]
        if not sound:
            sound.append(np.zeros(int(position * rate), dtype=np.float32))
        offset = 0
        for slide in piece:
            spoken_words, first = words_of(slide["say"])
            mine = times[offset : offset + len(spoken_words)]
            offset += len(spoken_words)
            slide["start"] = max(0.0, position + mine[0][0] - 0.35)
            written = slide["say"].split()
            for point in slide["points"]:
                point["time"] = position + mine[first[find(written, point["at"])]][0]
            begin = 0
            for n, word in enumerate(written):  # one caption for each sentence
                if word[-1] in ".?!" or n == len(written) - 1:
                    last = (first[n + 1] if n + 1 < len(first) else len(spoken_words)) - 1
                    captions.append((position + mine[first[begin]][0], position + mine[last][1], " ".join(written[begin : n + 1])))
                    begin = n + 1
        sound += [wave, np.zeros(int(PAUSE * rate), dtype=np.float32)]
        position += (len(wave) + len(sound[-1])) / rate

    slides[0]["start"] = 0.0
    sound.append(np.zeros(int(1.0 * rate), dtype=np.float32))
    voice = np.concatenate(sound)
    soundfile.write(args.folder / "voice.wav", voice / max(1.0, np.abs(voice).max()), rate)
    (args.folder / "timings.json").write_text(
        json.dumps({"seconds": len(voice) / rate, "slides": slides}, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (args.folder / "captions.srt").write_text(
        "\n".join(f"{n}\n{timestamp(a)} --> {timestamp(b)}\n{t}\n" for n, (a, b, t) in enumerate(captions, start=1)),
        encoding="utf-8",
    )
    print(f"{len(voice) / rate:.0f} s of speech")


if __name__ == "__main__":
    main()

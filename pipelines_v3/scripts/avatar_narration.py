"""Speak the text of an explainer video in one natural piece per slide, and find out when each word is said.

Started by make_video.sh. Input: video_text.json of the run
Output: <folder>/voice.wav, timings.json (for avatar_slides.py) and captions.srt

The time of each word comes from a small speech recogniser (wav2vec2, which FlashHead needs anyway): we know the text,
so it only has to find where each letter is. It also shows when the voice leaves out or changes words.

Every slide has the same voice, tone and speed, also a diagnosis. So [pause] and "tone" in the text are ignored.

The voice speaks some sentences much slower or quieter than others. So at the end, the speed and the loudness of all
sentences are made the same, see even_out(). The pitch stays the same. This needs ffmpeg.
How the speed is measured: only the time in which the voice really speaks counts, without the pauses inside a sentence. With the
pauses, "Take Lasix: 40 milligrams, once a day" seems normal, although its words are spoken much faster than all others.
After the change, every sentence is measured again. If one is still too fast or too slow, it is spoken again alone. If one is still
clearly different after that, there is no video. The speed of each sentence is in speed.json and in report.txt.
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
from avatar_common import note
from avatar_voice import spoken, timestamp
from avatar_voice_samples import VOICES, speak
from scipy.signal import resample_poly

PAUSE = 0.7  # seconds between two slides
TRIES = 6
# The normal speed while the voice speaks: the average of the earlier videos, in letters and in syllables per second. Both
# together are fairer than one of them, because "strength" has many letters and "a day a week" has many syllables.
LETTERS, SYLLABLES = 14.5, 4.6
FASTEST, SLOWEST = 1.5, 0.7  # more than this sounds unnatural
EVEN = 0.07  # each sentence may be at most this much faster or slower than normal at the end: nobody hears that
SILENT = 0.12  # seconds: a longer silence inside a sentence is a pause and not speaking
BETWEEN = 0.6  # seconds between two sentences of a slide, always the same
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
        change = max((abs(np.log(speed)) for *_, speed in speeds(text, times, wave, rate)), default=0.0)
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


def speech(wave: np.ndarray, rate: int, silent: float = SILENT) -> tuple[int, int, float]:
    """Where the voice starts and ends, as positions in the sound, and for how many seconds it really speaks in between."""
    size = int(0.01 * rate)
    if len(wave) < size:
        return 0, len(wave), 0.0
    parts = wave[: len(wave) // size * size].reshape(-1, size)
    level = np.sqrt((parts**2).mean(axis=1))
    loud = np.flatnonzero(level > max(0.003, 0.06 * np.percentile(level, 95)))
    if not len(loud):
        return 0, len(wave), 0.0
    silences = (np.diff(loud) - 1) * size / rate
    start, end = loud[0] * size, (loud[-1] + 1) * size
    return start, end, (end - start) / rate - float(silences[silences >= silent].sum())


def normal_seconds(words: list[str]) -> float:
    """How long these spoken words take at the normal speed, without pauses."""
    letters = sum(len(re.sub(r"[^A-Z]", "", word)) for word in words)
    syllables = 0
    for word in words:
        vowels = len(re.findall(r"[AEIOUY]+", word))
        silent = word.endswith("E") and not word.endswith("LE") and vowels > 1
        syllables += max(1, vowels - silent)
    return (letters / LETTERS + syllables / SYLLABLES) / 2


def cuts_of(text: str, times: list, seconds: float) -> list[tuple[int, int, float, float]]:
    """For each sentence: first and last word, and where it is cut out: in the middle of the silence between two sentences."""
    found = sentences_of(text)
    middle = [(times[a[1]][1] + times[b[0]][0]) / 2 for a, b in zip(found, found[1:])]
    return [(first, last, start, end) for (first, last), start, end in zip(found, [0.0, *middle], [*middle, seconds])]


def speeds(text: str, times: list, wave: np.ndarray, rate: int) -> list[tuple[int, int, float]]:
    """For each sentence: first and last word, and its speed. 1.0 is normal, 1.2 is 20 percent too fast."""
    words, _ = words_of(text)
    result = []
    for first, last, start, end in cuts_of(text, times, len(wave) / rate):
        spoken_for = speech(wave[int(start * rate) : int(end * rate)], rate)[2]
        result.append((first, last, normal_seconds(words[first : last + 1]) / max(spoken_for, 0.1)))
    return result


def at_normal_speed(part: np.ndarray, rate: int, words: list[str]) -> tuple[np.ndarray, float, float]:
    """One sentence at the normal speed: the sound, its speed before and its speed now."""
    normal = normal_seconds(words)
    before = now = normal / max(speech(part, rate)[2], 0.1)
    best, factor = (abs(now - 1), part, now), 1.0
    for _ in range(4):
        if best[0] <= EVEN / 4:
            break
        factor = float(np.clip(factor / now, SLOWEST, FASTEST))
        changed = change_speed(part, rate, factor)
        # The pauses became shorter or longer, too, so the same ones must count as pauses as before.
        now = normal / max(speech(changed, rate, SILENT / factor)[2], 0.1)
        if abs(now - 1) < best[0]:
            best = (abs(now - 1), changed, now)
    return best[1], before, best[2]


def alone(model, align, speaker: str, instruct: str | None, sentence: str) -> tuple[np.ndarray, int, list]:
    """One sentence, spoken again without the others: the take that is closest to the normal speed and has no stumbles."""
    words, best = words_of(sentence)[0], None
    for attempt in range(TRIES):
        wave, rate = speak(model, speaker, instruct, said(sentence), seed=100 + attempt)
        try:
            times, certain = align(wave, rate, words)
        except Exception:
            times, certain = estimate(wave, rate, words)
        wrong = stumbles(align.heard, words, certain) if getattr(align, "heard", "") else 0
        _, _, now = at_normal_speed(wave, rate, words)
        score = (abs(now - 1) <= EVEN, -wrong, -abs(now - 1))
        if best is None or score > best[0]:
            best = (score, wave, rate, times)
        if score[0] and not wrong:
            break
    return best[1:]


def even_out(pieces: list[dict], rate: int, again=None) -> list[dict]:
    """Give all sentences the same speed and loudness, and the same pause after each of them. Changes wave and times of each piece.

    again: speaks one sentence again if its speed can't be repaired. Returns the speed of every sentence, before and after.
    """
    found = []
    for piece in pieces:
        wave, times = piece["wave"], piece["times"]
        words, first_words = words_of(piece["text"])
        written = piece["text"].split()
        cuts = cuts_of(piece["text"], times, len(wave) / rate)
        parts, new_times, position = [], list(times), 0.0
        for number, (first, last, start, end) in enumerate(cuts):
            part, mine, moved = wave[int(start * rate) : int(end * rate)], list(times[first : last + 1]), start
            changed, before, now = at_normal_speed(part, rate, words[first : last + 1])
            sentence = " ".join(w for w, n in zip(written, first_words) if first <= n <= last)
            repeated = False
            if abs(now - 1) > EVEN and again:
                print(f"  speaking again, because the speed can't be repaired ({now:.2f}): {sentence}", flush=True)
                other, _, other_times = again(sentence)
                other_changed, _, other_now = at_normal_speed(other, rate, words[first : last + 1])
                if abs(other_now - 1) < abs(now - 1) and len(other_times) == len(mine):
                    part, mine, moved, changed, now, repeated = other, other_times, 0.0, other_changed, other_now, True
            ratio = len(changed) / max(1, len(part))
            talking = changed[np.abs(changed) > 0.01]
            level = 20 * np.log10(np.sqrt((talking**2).mean())) if len(talking) else LOUDNESS
            changed = changed * 10 ** (np.clip(LOUDNESS - level, -6, 6) / 20)
            # The same silence between all sentences. A little stays at both ends, so that no sound is cut off.
            begin, finish, _ = speech(changed, rate)
            begin, finish = max(0, begin - int(0.06 * rate)), min(len(changed), finish + int(0.12 * rate))
            changed = changed[begin:finish].copy()
            edge = min(len(changed) // 2, int(0.01 * rate))
            if edge:
                changed[:edge] *= np.linspace(0, 1, edge)
                changed[-edge:] *= np.linspace(1, 0, edge)
            for n, (a, b) in zip(range(first, last + 1), mine):
                new_times[n] = tuple(position + float(np.clip((t - moved) * ratio - begin / rate, 0, len(changed) / rate)) for t in (a, b))
            parts.append(changed.astype(np.float32))
            position += len(changed) / rate
            if number < len(cuts) - 1:
                parts.append(np.zeros(int((BETWEEN - 0.18) * rate), dtype=np.float32))
                position += len(parts[-1]) / rate
            found.append({"sentence": sentence, "before": round(before, 3), "speed": round(now, 3), "spoken_again": repeated})
            print(f"  speed {before:4.0%} -> {now:4.0%}  {sentence[:70]}", flush=True)
        piece["wave"], piece["times"] = np.concatenate(parts), new_times
    return found


def speed_report(found: list[dict]) -> list[str]:
    """What report.txt says about the speed. 100% is the normal speed."""
    now, before = [s["speed"] for s in found], [s["before"] for s in found]
    uneven = [s for s in found if abs(s["speed"] - 1) > EVEN]
    return [
        "=== 7. The speaking speed of the video. 100% is the normal speed, the same for every sentence",
        f"{len(found)} sentences. At the end: from {min(now):.0%} to {max(now):.0%}. Before they were made even: from {min(before):.0%} to {max(before):.0%}.",
        f"Spoken again alone: {sum(s['spoken_again'] for s in found)}",
        f"Pause between two sentences: always about {BETWEEN} seconds. Between two slides: about {PAUSE + 0.2:.1f} seconds.",
        "All sentences have the same speed." if not uneven else "NOT EVEN, please listen to these sentences:",
        *(f"- {s['speed']:.0%}: {s['sentence']}" for s in uneven),
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--voice", choices=list(VOICES), default="A")
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("Error: ffmpeg is missing, so the sentences can't get the same speed")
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

    found = even_out(recorded, rate, (lambda sentence: alone(model, align, speaker, instruct, sentence)) if speaker else None)
    lines = speed_report(found)
    (args.folder / "speed.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    note("7_speaking_speed", lines)
    print("\n".join(lines), flush=True)
    if any(abs(s["speed"] - 1) > 2 * EVEN for s in found):
        sys.exit("Error: at least one sentence is clearly faster or slower than the others, so no video is made")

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

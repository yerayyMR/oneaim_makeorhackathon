"""The avatar's website. Type a question; the answer appears as text, and then the avatar says it.

There are two modes, and only one runs at a time:
    record   answers only from the patient's Excel rows, see avatar_answer.py. Also shows the explainer video. The page has
             tabs: visits, medicines, tests, diagnoses and appointments. Their texts were made in advance from the Excel
             by avatar_tabs.py. The model writes every answer itself, except the emergency messages, when to call for help and side
             effects from the official leaflet. The questions that this patient can click on were written, answered and recorded in advance
             (make_answers.py), so the avatar speaks at once. All other answers are made live.
    advice   answers general health questions with the model's own knowledge, see avatar_advice.py.
In both modes, the patient can click on a difficult word, see avatar_explain.py. If FlashHead is installed, the face
speaks live, see avatar_face.py; otherwise there is a picture and the voice. The explainer video is only shown if it has
the same face and voice as the live answers. After the avatar told a diagnosis, it adds one kind sentence, see
avatar_empathy.py.

The menu in the top corner changes the page to German or Spanish, see web/page_texts.json. The explainer video follows it if
there is one in that language. In record mode, questions can be in English, German or Spanish, see avatar_language.py. The
answers in advice mode are still in English.

Everything runs on this machine; nothing goes to a cloud. Conversations are not saved: the page keeps them until it is
closed, and the questions are printed in the terminal. Only what the patient enters in the diary is saved, see avatar_diary.py.

Started by start.sh. The microphone needs the folder models/whisper-turbo, see that script.
"""

import argparse
import atexit
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from avatar_advice import MAX_HISTORY, advise
from avatar_answer import MAX_QUESTION, answer_in, clickable
from avatar_common import EXCEL, MESSAGES, PROJECT, RESULTS, load_prepared, load_words, patient_id
from avatar_diary import Diary
from avatar_empathy import ALL_SENTENCES, GENTLE_TEXTS, feeling, split_feeling
from avatar_explain import complete, difficult_words, explain, prepared_words_in, simpler
from avatar_language import (
    LANGUAGES,
    SPEAKING,
    detect,
    english_word,
    known_question,
    plain,
    fixed_texts,
    fixed_translation,
    spoken_in,
    stored,
    syllables,
    to_english,
    translate_reply,
    words_in,
)
from avatar_sources import load_visit

PAGE = PROJECT / "web" / "avatar.html"
PAGE_TEXTS = PROJECT / "web" / "page_texts.json"
LOGIN = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Digital assistant</title>
<meta name="viewport" content="width=device-width">
<body style="font:18px system-ui;max-width:22rem;margin:20vh auto;padding:0 1rem">
<form method="post" action="/login"><label>Password from the terminal<br>
<input name="password" type="password" autofocus style="font:inherit;width:100%;margin:.5rem 0;padding:.4rem"></label>
<button style="font:inherit;padding:.4rem 1rem">Open</button></form></body></html>"""
MAX_SOUND = 4_000_000  # bytes, about two minutes
URGENT = {"emergency", "crisis"}
SHARED = PROJECT / "shared"  # the face, and recordings of texts that are the same for every patient
PERSONAL = RESULTS / "recordings"  # recordings of texts about this patient stay in the folder of the run
# Parts of other sentences, recorded without the face. The other messages are always spoken alone.
PARTS = {
    "record": ["advice_before_row", "advice_after_row", "explain_after"],
    "advice": ["explain_after", "advice_mode_emergency"],
}
NEVER_SPOKEN = {"goodbye"}
NEVER_ENGLISH = {"not_translated"}
ONLY_RECORD = {"hello", "wait", "symptom", "advice", "worry", "not_found", "unrelated", "only_languages"}
# For the buttons in the tabs: which questions belong there
TAB_SHEETS = {"medicines": {"Medication"}, "tests": {"Lab", "Imaging"}, "diagnoses": {"Diagnosis"}, "appointments": {"Follow-up"}}
MAX_PART = 18  # words; only longer sentences are cut, because every cut can be heard
AT_ONCE = 8  # recordings that are made at the same time


def speaking_parts(text: str) -> list[str]:
    """Whole sentences, because only they sound natural. They are spoken at the same time, so the longest one decides how
    long the patient waits. Very long ones are cut at a comma."""
    parts = []
    for sentence in re.split(r"(?<=[.?!:]) +|\n+", text):
        while len(words := sentence.split()) > MAX_PART:
            cuts = [n for n in range(5, len(words) - 4) if words[n - 1][-1] in ",;"]
            if not cuts:
                break
            cut = min(cuts, key=lambda n: abs(n - len(words) / 2))
            parts.append(" ".join(words[:cut]))
            sentence = " ".join(words[cut:])
        parts.append(sentence)
    return [part for part in parts if re.search(r"\w", part)]


def recording(text: str, language: str = "en") -> str:
    """The name of the file with this text. "whole" keeps it apart from older recordings, which were cut into pieces.

    In the other languages, it also depends on the tone and the speed, so that a change there makes new recordings.
    """
    how = "" if language == "en" else f" {language} {SPEAKING[language]}"
    return hashlib.sha256(f"whole{how} {text}".encode()).hexdigest()[:16]


def kind_sentences(language: str) -> dict[str, bool]:
    """The kind sentences and the reply to worries in this language. True if they can stand at the end of an answer."""
    texts = {text: text in ALL_SENTENCES for text in GENTLE_TEXTS}
    return texts if language == "en" else {fixed_texts(language)[text]: last for text, last in texts.items() if text in fixed_texts(language)}


def even_speed(wave, rate: int, text: str, language: str):
    """A German or Spanish sentence at the normal speed, with the same pitch, as in the videos. Short ones stay as they are."""
    from avatar_narration import FASTEST, SLOWEST, change_speed

    if len(text.split()) < 4 or not len(wave) or not shutil.which("ffmpeg"):
        return wave
    factor = SPEAKING[language]["speed"] / (syllables(text) * rate / len(wave))
    return change_speed(wave, rate, min(FASTEST, max(SLOWEST, factor)))


def save(file: Path, data: bytes) -> None:
    """A stopped program leaves no half file behind."""
    new = file.with_suffix(f".{os.environ.get('SLURM_JOB_ID', '')}{os.getpid()}.new")  # several runs may record at the same time
    new.write_bytes(data)
    new.replace(file)


class Listener:
    """Speech to text with Whisper, on this machine."""

    def __init__(self, folder: Path):
        import torch
        from transformers import pipeline

        self.pipeline = pipeline(
            "automatic-speech-recognition", model=str(folder), dtype=torch.float16, device="cuda:0"
        )

    def text(self, sound: bytes) -> str:
        import numpy
        import soundfile

        wave, rate = soundfile.read(io.BytesIO(sound), dtype="float32", always_2d=True)
        wave = wave.mean(axis=1)
        # Whisper invents words when it hears only silence.
        if rate != 16000 or not 0.4 <= len(wave) / rate <= 30 or numpy.abs(wave).max() < 0.01:
            return ""
        result = self.pipeline(
            {"array": wave, "sampling_rate": rate},
            generate_kwargs={"language": "english", "task": "transcribe"},
        )
        return result["text"].strip()[:MAX_QUESTION]


class Voice:
    """Text to speech with Qwen3-TTS, on this machine. Fixed sentences are kept as files, personal answers are not."""

    def __init__(self, models: Path, letter: str):
        from avatar_voice import load_voice
        from avatar_voice_samples import VOICES

        name, self.speaker, self.instruct, label = VOICES[letter]
        if self.speaker is None:
            raise SystemExit(f"Error: voice {letter} sounds different in every answer. Use VOICE=A, B or C.")
        self.model = load_voice(models / name)
        self.folder = SHARED / f"voice_{letter}"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.personal: set[str] = set()  # texts about this patient
        (PERSONAL / "voice").mkdir(parents=True, exist_ok=True)
        self.busy = threading.Lock()
        self.rate = 24000
        print(f"voice {letter}: {label}", flush=True)

    def speak(self, texts: list[str], language: str = "en") -> list:
        """One sound for each text, all made at the same time."""
        import numpy
        import torch
        from avatar_voice import spoken

        if language == "en":
            said, tone, settings = [re.sub(r"(\d) ?mg\b", r"\1 milligrams", spoken(text)) for text in texts], self.instruct, {}
        else:
            said = [spoken_in(text, language) for text in texts]
            tone = (SPEAKING[language]["tone"] or self.instruct) if self.instruct else None
            settings = {"temperature": SPEAKING[language]["temperature"], "subtalker_temperature": SPEAKING[language]["temperature"]}
        done: dict[int, numpy.ndarray] = {}
        with self.busy:
            for attempt in range(4):
                todo = [n for n in range(len(said)) if n not in done]
                if not todo:
                    break
                torch.manual_seed(attempt + 1)
                waves, self.rate = self.model.generate_custom_voice(
                    text=[said[n] for n in todo],
                    language="English" if language == "en" else LANGUAGES[language]["name"],
                    speaker=self.speaker,
                    instruct=[tone] * len(todo),  # the same tone for a diagnosis, so that it is not slower
                    # About 12 for each second. German words are longer.
                    max_new_tokens=max(150, (12 if language == "en" else 16) * max(len(said[n].split()) for n in todo)),
                    **settings,
                )
                for n, wave in zip(todo, waves):
                    wave = numpy.asarray(wave, dtype=numpy.float32).squeeze()
                    speed = len(said[n].split()) / (len(wave) / self.rate)
                    # Far too fast or slow usually means missing or repeated words.
                    if 0.8 <= speed <= 5.5:
                        loud = numpy.flatnonzero(numpy.abs(wave) > 0.01)  # cut the silence at both ends
                        edge = int(0.05 * self.rate)
                        done[n] = wave[max(0, loud[0] - edge) : loud[-1] + edge] if len(loud) else wave
                        if language != "en":
                            done[n] = even_speed(done[n], self.rate, said[n], language)
                    else:
                        print(f"[voice: again, {speed:.1f} words per second] {said[n]}", flush=True)
        if len(done) < len(said):
            raise ValueError("no usable voice")
        return [done[n] for n in range(len(said))]

    def wav(self, wave) -> bytes:
        import numpy
        import soundfile

        output = io.BytesIO()
        soundfile.write(output, wave / max(1.0, numpy.abs(wave).max()), self.rate, format="WAV", subtype="PCM_16")
        return output.getvalue()

    def file(self, text: str, language: str = "en") -> Path:
        folder = self.folder if text not in self.personal else PERSONAL / "voice"
        return folder / f"{recording(text, language)}.wav"

    def record(self, texts: list[str], language: str = "en") -> None:
        """Say each text in one piece, as a person would, and keep it. Takes longer, so it is done before the start."""
        todo = sorted((t for t in dict.fromkeys(texts) if not self.file(t, language).exists()), key=len)
        for start in range(0, len(todo), AT_ONCE):
            batch = todo[start : start + AT_ONCE]
            for text, wave in zip(batch, self.speak(batch, language)):
                save(self.file(text, language), self.wav(wave))
            print(f"voice ({language}): {start + len(batch)} of {len(todo)} recorded", flush=True)

    def sound(self, text: str, language: str = "en") -> bytes:
        """A WAV file. Only the sentences without a recording are made now."""
        file = self.file(text, language)
        return file.read_bytes() if file.exists() else self.wav(self.wave(text, language))

    def wave(self, text: str, language: str = "en"):
        import numpy
        import soundfile

        if self.file(text, language).exists():
            return soundfile.read(self.file(text, language), dtype="float32")[0]
        kind = next((s for s, last in kind_sentences(language).items() if last and text.endswith(f" {s}")), "")
        if kind:  # both may be recorded already, and the second one has another tone
            told = text.removesuffix(f" {kind}")
            return numpy.concatenate(
                [self.wave(told, language), numpy.zeros(int(0.5 * self.rate), dtype=numpy.float32), self.wave(kind, language)]
            )
        parts = [text] if text in kind_sentences(language) else speaking_parts(text)
        new = [part for part in dict.fromkeys(parts) if not self.file(part, language).exists()]
        made = dict(zip(new, self.speak(new, language))) if new else {}
        waves = []
        for part in parts:
            wave = made[part] if part in made else soundfile.read(self.file(part, language), dtype="float32")[0]
            waves += [wave, numpy.zeros(int((0.35 if part[-1] in ".?!:" else 0.12) * self.rate), dtype=numpy.float32)]
        return numpy.concatenate(waves)


class LiveFace:
    """Starts avatar_face.py in its own environment and talks to it."""

    def __init__(self, home: Path, image: Path, kind: str, compiled: bool):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.address = f"http://127.0.0.1:{free.getsockname()[1]}"
        self.key = secrets.token_hex(16)
        python = home / "envs" / "live" / "bin" / "python"
        settings = os.environ | {"PATH": f"{python.parent}:{os.environ['PATH']}", "AVATAR_FACE_KEY": self.key}
        if not compiled:
            settings["TORCHDYNAMO_DISABLE"] = "1"  # starts much faster, but makes fewer pictures per second
        log = RESULTS / "logs" / f"face-{os.environ.get('SLURM_JOB_ID', os.getpid())}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        self.log = log
        command = [python, PROJECT / "scripts" / "avatar_face.py", "--code", home / "FlashHead", "--models", home / "models",
                   "--kind", kind, "--image", image, "--port", self.address.rsplit(":", 1)[1]]  # fmt: skip
        with log.open("w") as output:
            self.process = subprocess.Popen(command, env=settings, stdout=output, stderr=subprocess.STDOUT)
        atexit.register(self.process.kill)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def open(self, path: str, body: bytes | None = None, timeout: float = 120):
        return self.opener.open(urllib.request.Request(self.address + path, body, {"Key": self.key}), timeout=timeout)

    def wait(self, seconds: int) -> bool:
        """True when it is ready, False if it stopped or takes too long."""
        until = time.time() + seconds
        while self.process.poll() is None and time.time() < until:
            try:
                self.open("/ready", timeout=5).close()
                return True
            except (urllib.error.URLError, OSError):
                time.sleep(2)
        self.process.kill()
        return False


class Avatar:
    def __init__(self, args: argparse.Namespace):
        self.mode, self.model, self.patient = args.mode, args.model, patient_id()
        self.person, self.rows, _ = load_visit(args.model, EXCEL, self.patient) if args.mode == "record" else ({}, [], [])
        self.picture = SHARED / f"face_{args.face}.png"
        if not self.picture.exists():
            raise SystemExit(f"Error: {self.picture} is missing")
        self.name = f"face{args.face}_voice{args.voice}"
        self.clips = SHARED / f"clips_{self.name}"  # the fixed sentences and the listening face
        self.clips.mkdir(parents=True, exist_ok=True)
        # The face loads while the voice loads.
        self.face = None
        if args.live_face != "none" and args.voice != "none":
            if (args.home / "envs" / "live" / ".finished").exists():
                self.face = LiveFace(args.home, self.picture, args.live_face, args.compile_face)
            else:
                print("WARNING: FlashHead is not installed, so the face does not move", flush=True)
        self.voice = None if args.voice == "none" else Voice(args.home / "models", args.voice)
        listener_folder = args.home / "models" / "whisper-turbo"
        self.listener = Listener(listener_folder) if listener_folder.exists() else None
        self.busy = threading.Lock()  # one question at a time
        start = "advice_mode_" if self.mode == "advice" else ""
        self.hello, self.wait = MESSAGES[f"{start}hello"], MESSAGES[f"{start}wait"]
        # Texts that were made here, by the name that the page knows. The page can only hear and simplify these.
        self.texts: dict[str, str] = {}
        self.sources: dict[str, tuple[str, str]] = {}  # for each of these names: the language and the English text
        self.quick, self.answered_by = args.quick, "ai"
        self.record_all = self.mode == "advice"
        self.simple_backup: dict[str, str] = {}  # for an answer of the model: the simpler version that a person wrote
        self.spoken: dict[str, tuple[str, bytes]] = {}  # the last answers, to say them again; never on the disk
        self.answers = 0
        self.prepared = load_prepared(self.patient) if self.mode == "record" else []
        # The simpler version of each text that a person prepared.
        self.easier = {a["text"]: a["simple"] for a in self.prepared}
        self.easier |= {complete(word["text"]): complete(word["simple"]) for word in load_words() if word.get("simple")}
        answers = RESULTS / "answers.json"  # the questions that the page offers
        self.ready = json.loads(answers.read_text(encoding="utf-8"))["answers"] if self.mode == "record" and answers.exists() else {}
        words = {word["short"] for word in load_words() if word.get("short")}
        self.personal = {reply["text"] for found in self.ready.values() for reply in found["replies"].values()} | words
        self.personal |= {text for language in LANGUAGES for word in words if (text := fixed_translation(word, language))}
        if self.voice:
            self.voice.personal = self.personal
        (PERSONAL / "face").mkdir(parents=True, exist_ok=True)
        self.links: dict[str, list] = {}  # the sources of the texts that the page shows
        self.diary: Diary | None = None  # made when the page is opened
        self.told: set[str] = set()  # kind sentences and short explanations that the patient already heard
        # Chosen now, so that the prepared answers can be recorded with their sentence.
        self.feelings = {
            a["text"]: feeling(self.model, a["question"], {"type": "record", "text": a["text"]}, self.rows) for a in self.prepared
        }
        self.kind = []  # prepared answers with their sentence
        for a in self.prepared:
            if found := self.feelings[a["text"]]:
                print(f"[kind sentence for {found[0]}] {a['question']} {found[1]}", flush=True)
                self.kind.append(f"{a['text']} {found[1]}")
                self.easier[self.kind[-1]] = a["simple"]

    def video(self, language: str = "en") -> Path | None:
        """The explainer video of this run, if there is one in this language: video/video.mp4, later also video_de and video_es."""
        file = RESULTS / ("video" if language == "en" else f"video_{language}") / "video.mp4"
        return file if self.mode == "record" and file.exists() else None

    def captions(self, language: str = "en") -> str:
        """The captions of the video, in the format for browsers."""
        video = self.video(language)
        file = video.with_name("captions.srt") if video else None
        if file is None or not file.exists():
            return "WEBVTT\n"
        return "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d\d\d)", r"\1.\2", file.read_text(encoding="utf-8"))

    def allow(self, text: str, language: str = "en", english: str | None = None) -> str:
        name = hashlib.sha256(f"{'' if language == 'en' else language}{text}".encode()).hexdigest()[:24]
        self.texts[name], self.sources[name] = text, (language, english or text)
        return name

    def prepare(self) -> None:
        """Make the fixed sentences once, so that they play at once later."""
        if self.voice is None:
            return
        if self.face:
            print("Loading the live face.", flush=True)
            if not self.face.wait(1800):
                print(f"WARNING: the live face did not start, see {self.face.log}. There is a picture instead.", flush=True)
                self.face = None
        fixed = [
            text
            for key, text in MESSAGES.items()
            if key not in NEVER_SPOKEN.union(NEVER_ENGLISH, *PARTS.values())
            and (key not in ONLY_RECORD if self.mode == "advice" else not key.startswith("advice_mode_"))
        ]
        kind = self.kind if self.record_all else []
        if self.record_all:
            fixed += [text for pair in self.easier.items() for text in pair if text not in self.kind]
        else:  # when to call for help: never written by the model, and must be there at once
            fixed += [a["text"] for a in self.prepared if a.get("fixed")]
        parts = [part for key in PARTS[self.mode] for part in speaking_parts(MESSAGES[key])]
        if self.mode == "record":
            parts += ALL_SENTENCES + [word["short"] for word in load_words() if word.get("short")]
        self.record(parts, fixed, kind)
        self.record([], *self.ready_texts("en"), "en")
        for language in LANGUAGES if self.mode == "record" and not self.quick else ():

            def translated(texts: list[str]) -> list[str]:
                return [found for text in texts if (found := fixed_translation(text, language))]

            self.record([], *self.ready_texts(language), language)
            self.record(translated(parts), translated([*fixed, *(MESSAGES[key] for key in NEVER_ENGLISH)]), translated(kind), language)
        listening = self.clips / "listening.mp4"
        if self.face and not listening.exists():
            with self.face.open("/still?seconds=6", b"x") as video:
                self.save(listening, video.read())

    def ready_texts(self, language: str) -> tuple[list[str], list[str]]:
        """The answers that were made in advance: those without, and those with a kind sentence at the end."""
        replies = [found["replies"][language] for found in self.ready.values()]
        replies = [reply for reply in replies if reply["language"] == language and reply.get("translated") != "no"]
        return [r["text"] for r in replies if not r.get("feeling")], [r["text"] for r in replies if r.get("feeling")]

    def ready_reply(self, question: str, menu: str) -> dict | None:
        """The answer that was made in advance, if the question is exactly one that the page offers."""
        if match := known_question(question, menu):
            language, english = match
        else:
            language, english = "en", next((known for known in self.ready if plain(known) == plain(question)), "")
        if english not in self.ready:
            return None
        self.told.update(self.ready[english]["told"])
        found = self.ready[english]["replies"][language]
        return found | {"why": f"{found['why']}; made in advance"}

    def record(self, parts: list[str], fixed: list[str], kind: list[str], language: str = "en") -> None:
        """parts: only the voice. fixed: whole texts. kind: answers with a kind sentence, made of two recordings."""
        if self.face:
            missing = [text for text in dict.fromkeys(fixed + kind) if not self.clip(text, language).exists()]
        else:
            missing = [text for text in dict.fromkeys(fixed) if not self.voice.file(text, language).exists()]
        if missing:
            print(f"Recording {len(missing)} prepared texts ({language}). This is only needed once and takes some minutes.", flush=True)
        self.voice.record(parts + fixed, language)
        for number, text in enumerate(missing if self.face else [], start=1):
            with self.face.open("/speak?answer=0&first=1", self.voice.sound(text, language)) as video:
                self.save(self.clip(text, language), video.read())
            print(f"face ({language}): {number} of {len(missing)} recorded: {text[:60]}", flush=True)

    def clip(self, text: str, language: str = "en") -> Path:
        folder = self.clips if text not in self.personal else PERSONAL / "face"
        return folder / f"{recording(text, language)}.mp4"

    @staticmethod
    def save(file: Path, data: bytes) -> None:
        if len(data) < 5000:
            raise ValueError("the live face made no video, see its log")
        save(file, data)

    def reply(self, question: str, history: list[dict], menu: str) -> dict:
        began = time.time()
        with self.busy:
            if self.mode == "advice":
                found, language = advise(self.model, question, history), detect(question) or menu
                # The fixed messages, above all the emergency ones, have a translation.
                if language != "en" and not found["more"] and fixed_translation(found["text"], language):
                    found = translate_reply(self.model, found, language)
            else:
                found = self.ready_reply(question, menu) or answer_in(self.model, question, menu, self.person, self.rows, self.told, self.feelings, self.answered_by)
                if found.get("backup") in self.easier:
                    self.simple_backup[found.get("english", found["text"])] = self.easier[found["backup"]]
            print(f"[text; {time.time() - began:.1f} s]", flush=True)
            return self.finish(found, question)

    def explain(self, word: str, language: str) -> dict:
        with self.busy:
            english = word
            if language != "en":
                english = english_word(word, language) or to_english(self.model, word, language)[1] or word
            return self.finish(translate_reply(self.model, explain(self.model, english), language), word)

    def simpler(self, name: str) -> dict:
        language, text = self.sources[name]
        with self.busy:
            if text in self.easier:
                found = {"type": "simpler", "text": self.easier[text], "why": "prepared"}
            else:
                found = simpler(self.model, split_feeling(text)[0])
                if found["type"] != "simpler" and text in self.simple_backup:
                    found = {"type": "simpler", "text": self.simple_backup[text], "why": f"backup ({found['why']})"}
            found = found | {"links": found.get("links") or self.links.get(name, [])}  # the source stays the same
            return self.finish(translate_reply(self.model, found, language, self.rows), "simpler, please")

    def words(self, name: str) -> list[str]:
        with self.busy:
            return difficult_words(self.model, self.texts[name])

    def finish(self, found: dict, question: str) -> dict:
        """What the page gets to see."""
        language = found.get("language", "en")
        print(f"[{found['type']}; {language}; {found['why']}] {question}", flush=True)
        words = prepared_words_in(found["text"]) if language == "en" else words_in(found["text"], language)
        if found["type"] in URGENT:
            words = []
        if found["type"] == "explained":  # the word itself was just explained
            words = [w for w in words if w.lower() not in question.lower()]
        self.links[self.allow(found["text"], language, found.get("english"))] = found.get("links", [])
        return {
            "text": found["text"],
            "language": language,
            "more": found.get("more", ""),
            "links": found.get("links", []),
            "general": found["type"] == "explained",  # the whole text is an explanation, and not from the record
            "then": found.get("then", []),
            "urgent": found["type"] in URGENT,
            "words": words,
            "name": self.allow(found["text"], language, found.get("english")),
            "sound": self.voice is not None,
        }

    def speech(self, name: str):
        """The kind of file, and its parts as they become ready."""
        text, language = self.texts[name], self.sources[name][0]
        if self.face and self.clip(text, language).exists():
            return "video/mp4", [self.clip(text, language).read_bytes()]
        if name in self.spoken:
            kind, data = self.spoken[name]
            return kind, [data]
        self.answers += 1
        number, began = self.answers, time.time()
        sound = self.voice.sound(text, language)
        print(f"[voice; {time.time() - began:.1f} s]", flush=True)
        if self.face is None or self.face.process.poll() is not None:
            self.keep(name, "audio/wav", sound)
            return "audio/wav", [sound]

        def video():
            parts = []
            with self.face.open(f"/speak?answer={number}&first=1", sound) as stream:
                while part := stream.read1(65536):
                    if not parts:
                        print(f"[face; starts {time.time() - began:.1f} s after the text]", flush=True)
                    parts.append(part)
                    yield part
            if number == self.answers:  # otherwise a newer answer stopped it
                self.keep(name, "video/mp4", b"".join(parts))

        return "video/mp4", video()

    def keep(self, name: str, kind: str, data: bytes) -> None:
        self.spoken[name] = (kind, data)
        while len(self.spoken) > 10:
            self.spoken.pop(next(iter(self.spoken)))

    def ideas(self) -> list[str]:
        """Questions to click on. In advice mode, the page has its own."""
        if self.prepared:
            return [a["question"] for a in self.prepared if a.get("show")] 
        return list(self.ready) or clickable(self.rows)

    def record_tabs(self) -> dict | None:
        """The texts of the tabs, or None: then the page has no tabs. Each tab gets a button for the question about its rows."""
        file = RESULTS / "tabs.json"
        if self.mode != "record" or not file.exists():
            return None
        record = json.loads(file.read_text(encoding="utf-8"))
        for tab in record["tabs"]:
            fitting = [q for q, found in self.ready.items() if any(row.rsplit(" ", 1)[0] in TAB_SHEETS.get(tab["id"], ()) for row in found["rows"])]
            if fitting and tab["cards"]:
                tab["cards"][0]["ask"] = fitting[:2]
        return record

    def diary_of(self, record: dict) -> Diary:
        """The entries of the patient. Made again with the tabs, because these may have changed."""
        plans = next(t for t in record["tabs"] if t["id"] == "diary")["diary"]
        return Diary(RESULTS / "diary.json", plans)

    def word_texts(self, languages: list[str]) -> dict[str, dict[str, dict]]:
        """For each language: the words that were explained in advance, for the tabs."""
        found: dict[str, dict[str, dict]] = {language: {} for language in languages}
        for word in load_words():
            text = word.get("short") or word["text"]
            for language in languages:
                names = word["names"] if language == "en" else stored()["words"].get(word["names"][0], {}).get(language, [])
                translated = text if language == "en" else fixed_translation(text, language)
                if translated:
                    found[language] |= {name: {"text": translated, "source": word["source"]} for name in names}
        return found

    def offer(self, language: str, wanted: dict) -> dict | None:
        """When the video shows its button, in seconds: after the sentence about the diagnosis with the wanted words, until
        the part after the next one starts. A part can have several slides with the same title."""
        video = self.video(language)
        timings = video.with_name("timings.json") if video else None
        if timings is None or not timings.exists():
            return None
        slides = json.loads(timings.read_text(encoding="utf-8"))["slides"]
        titles = list(dict.fromkeys(slide["title"] for slide in slides))
        starts = [next(slide["start"] for slide in slides if slide["title"] == title) for title in titles]
        part = next((titles.index(slide["title"]) for slide in slides if slide["icon"] == "heart"), None)
        if part is None or part + 1 >= len(starts) or language not in wanted["after"]:
            return None
        for hour, minute, second, text in re.findall(r"--> (\d\d):(\d\d):(\d\d\.\d+)[^\n]*\n(.+)", self.captions(language)):
            end = int(hour) * 3600 + int(minute) * 60 + float(second)
            if starts[part] < end <= starts[part + 1] and re.search(wanted["after"][language], text, re.IGNORECASE):
                return {"question": wanted["question"], "from": end, "until": (starts + [end + 30])[part + 2]}
        return None

    def overview(self) -> dict:
        """For a page that was just opened. So the kind sentences can be said again."""
        self.told.clear()
        page = json.loads(PAGE_TEXTS.read_text(encoding="utf-8"))  # read again, so that a correction only needs a reload
        record = self.record_tabs()
        self.diary = self.diary_of(record) if record else None
        videos = [language for language in page["languages"] if self.video(language)]
        questions = {entry["en"]: {language: entry[language] for language in LANGUAGES} for entry in stored()["texts"] if entry["id"].endswith(".question")}

        def fixed(english: str, live: bool) -> dict:
            """A sentence in all languages. live: may it be spoken without a recording? That would delay the answer."""
            found = {}
            for language in page["languages"]:
                text = english if language == "en" else fixed_translation(english, language) or english
                spoken = language if text != english else "en"
                ready = self.voice is not None and (live or self.voice.file(text, spoken).exists())
                found[language] = {"text": text, "name": self.allow(text, spoken, english), "sound": ready}
            return found

        return {
            "mode": self.mode,
            "patient": self.person["Patient"] if self.mode == "record" else "",
            "texts": page["languages"],
            "hello": fixed(self.hello, True),
            "wait": fixed(self.wait, False),
            "listening": self.face is not None and (self.clips / "listening.mp4").exists(),
            "videos": videos,
            "offers": {language: self.offer(language, record["video"]) for language in videos} if record and record.get("video") else {},
            "diary": self.diary.days if self.diary else {},
            "tabs_draft": bool(record and record.get("generated") and not record.get("checked")),
            "tabs": record["tabs"] if record else [],
            "words": self.word_texts(list(page["languages"])) if record else {},
            "ideas": self.ideas(),
            "ideas_translated": questions | page["ideas"],
            "microphone": self.listener is not None,
        }


def read_history(data) -> list[dict]:
    """Earlier messages from the page, cut to a safe size."""
    if not isinstance(data, list):
        return []
    return [
        {"role": m["role"], "content": str(m.get("content", ""))[:2000]}
        for m in data[-MAX_HISTORY:]
        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
    ]


def menu_of(data: dict) -> str:
    """The language that the page sent, or English."""
    return data["language"] if data.get("language") in LANGUAGES else "en"


def make_handler(avatar: Avatar, password: str):
    session = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except (BrokenPipeError, ConnectionResetError):  # the browser stopped loading something
                self.close_connection = True

        def send(self, body: bytes, kind: str, status: int = 200, headers: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def send_video(self, file: Path) -> None:
            """Send the part that the browser asks for, so that people can jump in the video."""
            size = file.stat().st_size
            wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            start = int(wanted[1]) if wanted else 0
            end = min(int(wanted[2]) if wanted and wanted[2] else size - 1, size - 1)
            if start > end:
                self.send(b"", "video/mp4", 416, {"Content-Range": f"bytes */{size}"})
                return
            with file.open("rb") as video:
                video.seek(start)
                body = video.read(end - start + 1)
            headers = {"Accept-Ranges": "bytes"} | ({"Content-Range": f"bytes {start}-{end}/{size}"} if wanted else {})
            self.send(body, "video/mp4", 206 if wanted else 200, headers)

        def send_speech(self, name: str) -> None:
            started = False
            try:
                kind, parts = avatar.speech(name)
                for part in parts:
                    if not started:
                        self.send_response(200)
                        self.send_header("Content-Type", kind)
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()  # no length: the end of the connection is the end of the video
                        started = True
                    self.wfile.write(part)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                raise
            except Exception as error:  # the page still shows the text
                print(f"Error: no voice: {error!r}", flush=True)
                if not started:
                    self.send_json({"error": "no voice"}, 404)
            self.close_connection = True

        def send_json(self, data: dict, status: int = 200) -> None:
            self.send(json.dumps(data).encode(), "application/json", status)

        def allowed(self) -> bool:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("avatar")
            return cookie is not None and hmac.compare_digest(cookie.value.encode(), session.encode())

        def body(self, limit: int) -> bytes | None:
            length = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(length) if 0 < length <= limit else None

        def do_GET(self) -> None:
            path, _, query = self.path.partition("?")
            language = parse_qs(query).get("language", ["en"])[0]
            language = language if re.fullmatch("[a-z]{2}", language) else "en"  # it becomes part of a file name
            if path == "/":
                page = PAGE.read_bytes() if self.allowed() else LOGIN.encode()
                self.send(page, "text/html; charset=utf-8")
            elif not self.allowed():
                self.send_json({"error": "password needed"}, 403)
            elif path == "/data":
                self.send_json(avatar.overview())
            elif path == "/face.png":
                self.send(avatar.picture.read_bytes(), "image/png")
            elif path == "/video.mp4" and (video := avatar.video(language)):
                self.send_video(video)
            elif path == "/captions.vtt":
                self.send(avatar.captions(language).encode(), "text/vtt; charset=utf-8")
            elif path == "/listening.mp4" and (avatar.clips / "listening.mp4").exists():
                self.send_video(avatar.clips / "listening.mp4")
            elif path.startswith("/speech/") and path[8:] in avatar.texts and avatar.voice:
                self.send_speech(path[8:])
            else:
                self.send_json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            path = self.path.split("?")[0]
            if path == "/login":
                given = parse_qs((self.body(1000) or b"").decode(errors="replace")).get("password", [""])[0]
                if hmac.compare_digest(given.strip().encode(), password.encode()):
                    cookie = f"avatar={session}; HttpOnly; SameSite=Strict; Path=/"
                    self.send(b"", "text/plain", 303, {"Location": "/", "Set-Cookie": cookie})
                else:
                    time.sleep(1)  # slows down guessing
                    self.send(LOGIN.encode(), "text/html; charset=utf-8", 403)
                return
            if not self.allowed():
                self.send_json({"error": "password needed"}, 403)
                return
            try:
                if path == "/ask":
                    data = json.loads(self.body(60000) or b"{}")
                    self.send_json(avatar.reply(str(data.get("question", "")), read_history(data.get("history")), menu_of(data)))
                elif path in ("/explain", "/simpler", "/words"):
                    data = json.loads(self.body(2000) or b"{}")
                    if path == "/explain":
                        self.send_json(avatar.explain(str(data.get("word", "")), menu_of(data)))
                    elif data.get("name") not in avatar.texts:
                        self.send_json({"error": "not found"}, 404)
                    elif path == "/simpler":
                        self.send_json(avatar.simpler(data["name"]))
                    else:
                        self.send_json({"words": avatar.words(data["name"])})
                elif path == "/diary" and avatar.diary:
                    data = json.loads(self.body(2000) or b"{}")
                    problem = avatar.diary.write(data.get("day"), data.get("item"), data.get("entry"))
                    self.send_json({"error": problem} if problem else {"day": avatar.diary.days.get(data["day"], {})}, 400 if problem else 200)
                elif path == "/diary/clear" and avatar.diary:
                    avatar.diary.clear()
                    self.send_json({"day": {}})
                elif path == "/listen" and avatar.listener:
                    sound = self.body(MAX_SOUND)
                    with avatar.busy:
                        text = avatar.listener.text(sound) if sound else ""
                    self.send_json({"text": text})
                else:
                    self.send_json({"error": "not found"}, 404)
            except Exception as error:  # the page then says that the avatar is not available
                print(f"Error: {error!r}", flush=True)
                self.send_json({"error": "no answer"}, 500)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["record", "advice"], default="record")
    parser.add_argument("--model", required=True)
    parser.add_argument("--home", type=Path, required=True, help="folder with the voice and the face")
    parser.add_argument("--face", type=int, choices=[1, 2, 3, 4], default=4)
    parser.add_argument("--voice", choices=["A", "B", "C", "none"], default="A")
    parser.add_argument("--live-face", choices=["lite", "pro", "none"], default="lite", help="the FlashHead model")
    parser.add_argument("--compile-face", action="store_true", help="slower start, but more pictures per second")
    parser.add_argument("--only-record", action="store_true", help="only make the recordings that are missing, and stop")
    parser.add_argument("--quick", action="store_true", help="no German and Spanish recordings: these answers start a little later")
    args = parser.parse_args()

    # Only the environment "face" has ffmpeg, which brings the German and Spanish sentences to the same speed.
    os.environ["PATH"] += f":{args.home / 'envs' / 'face' / 'bin'}"
    avatar = Avatar(args)
    avatar.prepare()
    if args.only_record:
        print("All recordings are ready.")
        return
    password = os.environ.get("AVATAR_PASSWORD") or secrets.token_hex(4)
    server = ThreadingHTTPServer(("0.0.0.0", 0), make_handler(avatar, password))
    line = "=" * 60
    print(f"\n{line}\nThe avatar is ready in {args.mode} mode.")
    print(f"Face {args.face}, {'moving' if avatar.face else 'picture only'}. Voice {args.voice}. Microphone: {'on' if avatar.listener else 'off'}.")
    if args.mode == "record":
        print(f"Run: {RESULTS.parent.name}, {RESULTS.name}. All answers are written by {args.model}.")
        print(f"Video: {'yes' if avatar.video() else 'none yet'}. Tabs: {'yes' if avatar.record_tabs() else 'none yet'}.")
    print(f"\nADDRESS:  {socket.gethostname()}:{server.server_port}\nPASSWORD: {password}")
    print(f"\nForward the address in the Ports tab of VS Code. Stop with Ctrl+C.\n{line}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()

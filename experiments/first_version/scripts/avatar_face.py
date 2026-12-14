"""Keep FlashHead loaded and make the face speak during live answers. A helper of avatar_website.py, which starts it.

It runs in the environment "live" of final/install/setup_live_avatar.sh, and only answers to this machine:
    GET  /ready                          200 when the model is loaded
    POST /speak?answer=<n>&first=<0|1>   a WAV file in; a video out, which is sent while it is still being made
    POST /still?seconds=<n>              the face listens without speaking; the video can be repeated without a jump

The video starts as soon as it can play to its end without a pause, according to the speed measured so far. A new
answer stops an older one.
"""

import argparse
import io
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import librosa
import numpy as np

SIZE = 512
SAFETY = 1.25  # expect to be this much slower than measured, because the voice uses the GPU at the same time


class Face:
    def __init__(self, models: Path, kind: str, image: Path):
        from flash_head import inference

        self.tools = inference
        self.pipeline = inference.get_pipeline(
            world_size=1, ckpt_dir=str(models / "flashhead"), wav2vec_dir=str(models / "wav2vec2"), model_type=kind
        )
        inference.get_base_data(self.pipeline, cond_image_path_or_dir=str(image), base_seed=42, use_face_crop=False)
        self.settings = inference.get_infer_params()
        self.fps, self.rate = self.settings["tgt_fps"], self.settings["sample_rate"]
        self.overlap = self.settings["motion_frames_num"]
        self.step = self.settings["frame_num"] - self.overlap  # new pictures in each piece
        self.heard = deque(maxlen=self.rate * self.settings["cached_audio_duration"])
        self.busy = threading.Lock()
        self.newest = 0
        self.seconds_per_piece = 2.0
        self.start_again()
        librosa.resample(np.zeros(2400), orig_sr=24000, target_sr=self.rate)  # loads slowly the first time
        began = time.time()
        for _ in range(4):  # the first pieces are slower
            self.piece(np.zeros(self.step * self.rate // self.fps, dtype=np.float32))
        print(f"first four pieces: {time.time() - began:.1f} s, now {self.step / self.seconds_per_piece:.1f} pictures per second")
        self.start_again()

    def start_again(self) -> None:
        """Back to the pose of the picture."""
        self.pipeline.reset_person_name()
        self.heard.extend([0.0] * self.heard.maxlen)

    def piece(self, sound: np.ndarray) -> np.ndarray:
        """The pictures for the next piece of sound, as in generate_video.py of FlashHead."""
        began = time.time()
        self.heard.extend(sound.tolist())
        end = self.settings["cached_audio_duration"] * self.fps
        heard = self.tools.get_audio_embedding(self.pipeline, np.array(self.heard), end - self.settings["frame_num"], end)
        pictures = self.tools.run_pipeline(self.pipeline, heard)[self.overlap :].cpu().numpy().astype(np.uint8)
        self.seconds_per_piece = time.time() - began
        return pictures

    def pieces(self, sound: np.ndarray, answer: int):
        """All pictures for a sound, piece by piece, until a newer answer comes."""
        length = self.step * self.rate // self.fps
        sound = np.pad(sound, (0, -len(sound) % length))
        for start in range(0, len(sound), length):
            if answer < self.newest:
                return
            yield self.piece(sound[start : start + length])


def encoder(wav: str, seconds: float) -> subprocess.Popen:
    """ffmpeg: pictures in, a video out that a browser can play before it is complete."""
    command = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}", "-r", "25", "-i", "-",
               "-i", wav, "-map", "0:v", "-map", "1:a", "-t", f"{seconds:.2f}",
               "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-crf", "20", "-g", "25", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "128k", "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "-"]  # fmt: skip
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def speak(face: Face, wav: bytes, answer: int, first: bool):
    """The video, in parts as they become ready."""
    sound, _ = librosa.load(io.BytesIO(wav), sr=face.rate, mono=True)
    seconds = len(sound) / face.rate
    output: queue.Queue = queue.Queue()

    with tempfile.NamedTemporaryFile(suffix=".wav") as file:
        file.write(wav)
        file.flush()
        process = encoder(file.name, seconds)

        def read() -> None:
            while part := process.stdout.read1(65536):
                output.put(part)
            output.put(None)

        def make() -> None:
            # This thread never waits for the browser, so the GPU is free again as early as possible.
            try:
                with face.busy:
                    if first:
                        face.start_again()
                    for number, pictures in enumerate(face.pieces(sound, answer), start=1):
                        process.stdin.write(pictures.tobytes())
                        process.stdin.flush()
                        made = number * face.step / face.fps
                        left = max(0.0, seconds - made) * face.fps / face.step * face.seconds_per_piece * SAFETY
                        if left <= seconds:
                            may_start.set()
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            finally:
                may_start.set()

        may_start = threading.Event()
        threading.Thread(target=read, daemon=True).start()
        threading.Thread(target=make, daemon=True).start()
        try:
            may_start.wait()
            while (part := output.get()) is not None:
                yield part
        finally:
            process.kill()
            process.wait()


def still(face: Face, seconds: int) -> bytes:
    """Forwards and then backwards, so that the end fits to the beginning."""
    with face.busy:
        face.start_again()
        silence = np.zeros(int(seconds * face.rate), dtype=np.float32)
        pictures = np.concatenate(list(face.pieces(silence, face.newest)))
    pictures = np.concatenate([pictures, pictures[-2:0:-1]])
    with tempfile.NamedTemporaryFile(suffix=".mp4") as file:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE}x{SIZE}", "-r", "25", "-i", "-",
             "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", file.name],
            input=pictures.tobytes(), check=True,
        )  # fmt: skip
        return Path(file.name).read_bytes()


def make_handler(key: str, state: dict):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def allowed(self) -> bool:
            if self.headers.get("Key") == key:
                return True
            self.send_error(403)
            return False

        def do_GET(self) -> None:
            if self.allowed():
                self.send_response(200 if "face" in state else 503)
                self.end_headers()

        def do_POST(self) -> None:
            if not self.allowed():
                return
            path, _, query = self.path.partition("?")
            options = {name: int(values[0]) for name, values in parse_qs(query).items()}
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            face = state["face"]
            if path == "/still":
                video = still(face, options["seconds"])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(video)
                return
            answer = options["answer"]
            face.newest = max(face.newest, answer)
            self.send_response(200)
            self.end_headers()  # no length: the end of the connection is the end of the video
            try:
                for part in speak(face, body, answer, bool(options["first"])):
                    self.wfile.write(part)
                    self.wfile.flush()
                print(f"answer {answer}: {face.step / face.seconds_per_piece:.1f} pictures per second", flush=True)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser closed the page or asked something new

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", type=Path, required=True, help="folder of FlashHead")
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--kind", choices=["lite", "pro"], default="lite")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    models, image = args.models.resolve(), args.image.resolve()
    os.chdir(args.code)  # FlashHead looks for its settings there
    sys.path.insert(0, str(args.code))

    state: dict = {}
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(os.environ["AVATAR_FACE_KEY"], state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["face"] = Face(models, args.kind, image)
    print("ready", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()

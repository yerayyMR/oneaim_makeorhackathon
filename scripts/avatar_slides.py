"""Draw moving slides in time with the voice, put the avatar beside them, and save the video.

Started by scripts/run_explainer.sh, after avatar_narration.py. With --preview, it only saves single pictures.
"""

import argparse
import json
import math
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

WIDTH, HEIGHT, FPS = 1920, 1080, 25
FONTS = Path(__file__).resolve().parent.parent / "web" / "fonts"
COLORS = {"teal": (11, 107, 107), "blue": (33, 84, 156), "red": (176, 32, 32)}
INK, SOFT, WHITE = (23, 37, 43), (85, 103, 110), (255, 255, 255)
LEFT, CARD = 100, 1180  # left edge and width of the cards
FACE, FACE_X, FACE_Y = 480, 1360, 270  # size and place of the avatar


@lru_cache
def font(weight: str, size: int):
    return ImageFont.truetype(FONTS / f"Lato-{weight}.ttf", size)


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def wrap(text: str, kind, width: int) -> list[str]:
    lines = [""]
    for word in text.split(" "):
        longer = f"{lines[-1]} {word}".strip()
        if kind.getlength(longer) <= width or not lines[-1]:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def icon(name: str, color: tuple, size: int) -> Image.Image:
    """A white symbol on a coloured circle, drawn four times larger for smooth edges."""
    s = 400
    image = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(image)
    d.ellipse((0, 0, s - 1, s - 1), fill=color)
    w = WHITE
    if name == "heart":
        d.ellipse((95, 110, 210, 225), fill=w)
        d.ellipse((190, 110, 305, 225), fill=w)
        d.polygon([(104, 198), (296, 198), (200, 310)], fill=w)
        d.line([(80, 205), (160, 205), (185, 160), (215, 255), (238, 205), (320, 205)], fill=color, width=14, joint="curve")
    elif name == "pill":
        part = Image.new("RGBA", (s, s))
        p = ImageDraw.Draw(part)
        p.rounded_rectangle((90, 150, 310, 250), 50, fill=w)
        p.rounded_rectangle((204, 162, 298, 238), 38, fill=color)
        p.rectangle((204, 162, 240, 238), fill=color)
        image.alpha_composite(part.rotate(40, Image.BICUBIC))
    elif name == "tube":
        d.rounded_rectangle((150, 85, 250, 110), 10, fill=w)
        d.rounded_rectangle((162, 100, 238, 315), 38, fill=w)
        d.rounded_rectangle((176, 190, 224, 301), 24, fill=color)
        d.rectangle((176, 190, 224, 220), fill=color)
    elif name == "calendar":
        d.rounded_rectangle((95, 110, 305, 300), 22, fill=w)
        d.rectangle((112, 168, 288, 283), fill=color)
        for x in (145, 255):
            d.rounded_rectangle((x - 10, 85, x + 10, 135), 10, fill=w)
        for y in (190, 235):
            for x in (135, 185, 235):
                d.rounded_rectangle((x, y, x + 30, y + 30), 6, fill=w)
    elif name == "house":
        d.polygon([(200, 85), (75, 200), (325, 200)], fill=w)
        d.rectangle((112, 190, 288, 300), fill=w)
        d.rectangle((175, 225, 225, 300), fill=color)
    elif name == "alert":
        d.polygon([(200, 75), (70, 290), (330, 290)], fill=w)
        d.rounded_rectangle((187, 145, 213, 225), 12, fill=color)
        d.ellipse((185, 240, 215, 270), fill=color)
    elif name == "check":
        d.line([(110, 205), (175, 270), (295, 140)], fill=w, width=38, joint="curve")
        for x, y in ((110, 205), (295, 140)):
            d.ellipse((x - 19, y - 19, x + 19, y + 19), fill=w)
    else:  # person
        d.ellipse((150, 85, 250, 185), fill=w)
        d.pieslice((95, 205, 305, 415), 180, 360, fill=w)
    return image.resize((size, size), Image.LANCZOS)


def card(point: dict, color: tuple, active: bool) -> Image.Image:
    """One point of a slide. Around it are 30 free pixels for the shadow."""
    urgent = point.get("tag") == "URGENT"
    title, small = font("Bold", 54), font("Medium", 40)
    tag = point.get("tag")
    tag_width = int(font("Black", 28).getlength(tag)) + 44 if tag else 0
    lines = wrap(point["text"], title, CARD - 100 - tag_width)
    details = wrap(point["detail"], small, CARD - 90) if point.get("detail") else []
    height = 56 + 66 * len(lines) + 52 * len(details)
    image = Image.new("RGBA", (CARD + 60, height + 60))
    shadow = Image.new("RGBA", image.size)
    ImageDraw.Draw(shadow).rounded_rectangle((30, 38, CARD + 30, height + 38), 24, fill=(20, 50, 60, 60 if active else 34))
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(image)
    back, ink, soft = (color, WHITE, (255, 232, 232)) if urgent else (WHITE, INK, SOFT)
    d.rounded_rectangle((30, 30, CARD + 30, height + 30), 24, fill=back, outline=color if active else (222, 231, 233), width=5 if active else 2)
    d.rounded_rectangle((54, 56, 64, height + 4), 5, fill=WHITE if urgent else color)
    y = 54
    for line in lines:
        d.text((90, y), line, font=title, fill=ink)
        y += 66
    for line in details:
        d.text((90, y + 2), line, font=small, fill=soft)
        y += 52
    if tag:
        right = CARD + 4
        d.rounded_rectangle((right - tag_width, 54, right, 102), 24, fill=WHITE if urgent else color)
        d.text((right - tag_width / 2, 78), tag, font=font("Black", 28), fill=color if urgent else WHITE, anchor="mm")
    return image


def paste(frame: Image.Image, layer: Image.Image, x: float, y: float, strength: float = 1.0) -> None:
    if strength <= 0:
        return
    mask = layer.getchannel("A")
    if strength < 1:
        mask = mask.point(lambda a: int(a * strength))
    frame.paste(layer.convert("RGB"), (round(x), round(y)), mask)


class Slide:
    def __init__(self, data: dict, end: float):
        self.start, self.end = data["start"], end
        self.color = COLORS[data["color"]]
        self.icon = icon(data["icon"], self.color, 260)
        kind = font("Black", 76)
        self.title = Image.new("RGBA", (int(kind.getlength(data["title"])) + 10, 110))
        ImageDraw.Draw(self.title).text((0, 5), data["title"], font=kind, fill=INK)
        self.times = [point["time"] for point in data["points"]]
        self.cards = [(card(p, self.color, False), card(p, self.color, True)) for p in data["points"]]
        heights = [normal.height - 60 for normal, _ in self.cards]
        space = 34
        top = 300 + max(0, (640 - sum(heights) - space * (len(heights) - 1)) // 3)
        self.tops = [top + sum(heights[:n]) + space * n for n in range(len(heights))]

    def draw(self, frame: Image.Image, t: float) -> None:
        here = t - self.start
        leaving = ease((t - (self.end - 0.35)) / 0.35) if self.end else 0.0
        move, strength = -140 * leaving, 1 - leaving
        arrive = ease(here / 0.6)
        size = max(8, int(130 * (0.6 + 0.4 * arrive) * (1 + 0.035 * math.sin(t * 2.6))))
        paste(frame, self.icon.resize((size, size), Image.BILINEAR), LEFT + 65 - size / 2 + move, 190 - size / 2, arrive * strength)
        paste(frame, self.title, LEFT + 165 + 90 * (1 - arrive) + move, 136, arrive * strength)
        current = max((n for n, start in enumerate(self.times) if t >= start), default=-1)
        for n, (start, (normal, active)) in enumerate(zip(self.times, self.cards)):
            shown = ease((t - start + 0.15) / 0.5)
            paste(frame, active if n == current else normal, LEFT - 30 + 110 * (1 - shown) + move, self.tops[n] - 30, shown * strength)


def background(t: float) -> Image.Image:
    """Two soft clouds of colour that drift slowly."""
    y, x = np.mgrid[0:135, 0:240] / np.array([135, 240]).reshape(2, 1, 1)
    base = np.array([244, 248, 248], dtype=float)[None, None]
    for cx, cy, color in (
        (0.2 + 0.12 * math.sin(t * 0.21), 0.85 + 0.1 * math.cos(t * 0.17), (205, 232, 229)),
        (0.85 + 0.1 * math.cos(t * 0.19), 0.1 + 0.12 * math.sin(t * 0.23), (212, 225, 243)),
    ):
        near = np.exp(-(((x - cx) * 1.4) ** 2 + (y - cy) ** 2) / 0.16)[..., None]
        base = base * (1 - near) + np.array(color) * near
    return Image.fromarray(base.astype(np.uint8)).resize((WIDTH, HEIGHT), Image.BICUBIC)


class Show:
    def __init__(self, timings: dict):
        self.seconds = timings["seconds"]
        data = timings["slides"]
        ends = [slide["start"] for slide in data[1:]] + [None]
        self.slides = [Slide(slide, end) for slide, end in zip(data, ends)]
        big = Image.new("L", (FACE * 4, FACE * 4))
        ImageDraw.Draw(big).rounded_rectangle((0, 0, FACE * 4 - 1, FACE * 4 - 1), 160, fill=255)
        self.face_mask = big.resize((FACE, FACE), Image.LANCZOS)
        self.frame_shadow = Image.new("RGBA", (FACE + 80, FACE + 80))
        ImageDraw.Draw(self.frame_shadow).rounded_rectangle((34, 44, FACE + 46, FACE + 56), 46, fill=(20, 50, 60, 70))
        self.frame_shadow = self.frame_shadow.filter(ImageFilter.GaussianBlur(14))

    def frame(self, t: float, face: Image.Image) -> Image.Image:
        image = background(t)
        slide = next(s for s in reversed(self.slides) if t >= s.start)
        slide.draw(image, t)
        paste(image, self.frame_shadow, FACE_X - 40, FACE_Y - 40)
        image.paste(face, (FACE_X, FACE_Y), self.face_mask)
        d = ImageDraw.Draw(image)
        middle = FACE_X + FACE / 2
        d.text((middle, FACE_Y + FACE + 48), "Your digital assistant", font=font("Bold", 34), fill=INK, anchor="mm")
        d.text((middle, FACE_Y + FACE + 92), "AI-generated person and voice, not a doctor", font=font("Medium", 24), fill=SOFT, anchor="mm")
        count, gap = len(self.slides), 14
        width = (WIDTH - 2 * LEFT - gap * (count - 1)) / count
        for n, s in enumerate(self.slides):  # progress
            x = LEFT + n * (width + gap)
            d.rounded_rectangle((x, 1010, x + width, 1020), 5, fill=(211, 222, 224))
            done = min(1.0, max(0.0, (t - s.start) / ((s.end or self.seconds) - s.start)))
            if done * width >= 10:
                d.rounded_rectangle((x, 1010, x + done * width, 1020), 5, fill=s.color)
        return image


def faces(avatar: Path):
    """The frames of the avatar video, and then its last frame again and again."""
    command = ["ffmpeg", "-v", "error", "-i", avatar, "-an", "-vf", f"fps={FPS},scale={FACE}:{FACE}:flags=lanczos",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]  # fmt: skip
    with subprocess.Popen(command, stdout=subprocess.PIPE) as reader:
        image = None
        while len(raw := reader.stdout.read(FACE * FACE * 3)) == FACE * FACE * 3:
            image = Image.frombytes("RGB", (FACE, FACE), raw)
            yield image
    while image is not None:
        yield image


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, required=True, help="with timings.json, voice.wav and captions.srt")
    parser.add_argument("--avatar", type=Path, required=True, help="video of the avatar, or a picture for --preview")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", type=float, nargs="*", help="only save pictures of these seconds")
    args = parser.parse_args()
    show = Show(json.loads((args.folder / "timings.json").read_text(encoding="utf-8")))

    if args.preview is not None:
        face = Image.open(args.avatar).convert("RGB").resize((FACE, FACE), Image.LANCZOS)
        for t in args.preview:
            show.frame(t, face).save(args.output / f"slide_{t:06.1f}.png")
        return

    total = math.ceil(show.seconds * FPS)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
               "-i", args.folder / "voice.wav", "-i", args.folder / "captions.srt", "-map", "0:v", "-map", "1:a", "-map", "2",
               "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
               "-c:s", "mov_text", "-metadata:s:s:0", "language=eng", "-metadata", "comment=AI-generated person and voice. Not medical advice.",
               "-movflags", "+faststart", args.output]  # fmt: skip
    with subprocess.Popen(command, stdin=subprocess.PIPE) as writer:
        for n, face in zip(range(total), faces(args.avatar)):
            writer.stdin.write(show.frame(n / FPS, face).tobytes())
            if n % 500 == 0:
                print(f"frame {n} of {total}", flush=True)
        writer.stdin.close()
    if writer.returncode:
        raise SystemExit("Error: ffmpeg could not save the video")


if __name__ == "__main__":
    main()

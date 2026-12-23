"""Clips made from a still, stills for the video model, and frames for the critic."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.media import ffmpeg
from app.media.captions import load_font
from app.media.stage import FPS, H, Stage, W


def cheap_clip(stage: Stage, move: str, seconds: float, out: Path) -> None:
    """Camera motion made from the still. No model is involved."""
    n = round(seconds * FPS)
    tmp = out.with_suffix(".tmp.mp4")
    with ffmpeg.slots:
        p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                              "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                              "-crf", "17", "-pix_fmt", "yuv420p", str(tmp)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for i in range(n):
                p.stdin.write(stage.frame(move, i / (n - 1)).tobytes())
        except BrokenPipeError:
            pass  # ffmpeg stopped; its message is raised below
        _, err = p.communicate()
        if p.returncode:
            raise RuntimeError(f"ffmpeg: {err.decode(errors='replace')[-300:]}")
    tmp.replace(out)


def video_still(stage: Stage, out: Path) -> None:
    """The first frame we give the video model: the same composed picture, at the model's size."""
    stage.frame().crop((0, 24, W, H - 24)).resize((480, 832), Image.Resampling.LANCZOS).save(out, quality=95)


def critic_frames(clip: Path, folder: Path) -> list[Path]:
    """Five evenly spaced frames, from first to last."""
    folder.mkdir(parents=True, exist_ok=True)
    seconds = ffmpeg.probe(clip)
    paths = [folder / f"{i + 1}.jpg" for i in range(5)]
    for i, path in enumerate(paths):
        ffmpeg.run("-ss", f"{(seconds - 0.15) * i / 4:.3f}", "-i", clip, "-frames:v", 1, "-vf", "scale=540:-2", "-q:v", 3, path)
    return paths


def contact_sheet(frames: list[Path]) -> Path:
    """The frames side by side with their numbers, 2000 pixels wide: the critic's model takes 3 images at most."""
    pictures = [Image.open(f).convert("RGB") for f in frames]
    w, h = 384, round(384 * pictures[0].height / pictures[0].width)
    sheet = Image.new("RGB", ((w + 20) * len(pictures) - 20, h + 50), "white")
    draw = ImageDraw.Draw(sheet)
    for i, picture in enumerate(pictures):
        sheet.paste(picture.resize((w, h)), (i * (w + 20), 50))
        draw.text((i * (w + 20) + w / 2, 25), f"Frame {i + 1}", "black", load_font(32, 100, 700), anchor="mm")
    out = frames[0].with_name("sheet.jpg")
    sheet.save(out, quality=90)
    return out

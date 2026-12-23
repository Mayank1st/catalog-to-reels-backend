"""Clips made from a still, stills for the video model, and frames for the critic."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from app.media import ffmpeg
from app.media.captions import load_font
from app.media.stage import FPS, H, Stage, W

CRITIC_FRAMES = 5


def cheap_clip(stage: Stage, move: str, seconds: float, out: Path) -> None:
    """Camera motion made from the still. We draw every frame and ffmpeg joins them. No AI is involved."""
    frame_count = round(seconds * FPS)
    temporary_path = out.with_suffix(".tmp.mp4")
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        # The input: raw pictures that we write to ffmpeg's standard input ("-")
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        # The output: an H.264 video
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
        str(temporary_path),
    ]
    with ffmpeg.slots:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for index in range(frame_count):
                progress = index / (frame_count - 1)  # from 0 to 1
                picture = stage.frame(move, progress)
                process.stdin.write(picture.tobytes())
        except BrokenPipeError:
            pass  # ffmpeg stopped early; its error is raised below
        _, stderr = process.communicate()
        if process.returncode != 0:
            raise ffmpeg.make_error(stderr)
    temporary_path.replace(out)


def video_still(stage: Stage, out: Path) -> None:
    """The picture the video model starts from: our composed frame, at the model's size."""
    picture = stage.frame()
    # The model's format is a little wider, so cut 24 pixels from the top and the bottom
    picture = picture.crop((0, 24, W, H - 24))
    picture = picture.resize((480, 832), Image.Resampling.LANCZOS)
    picture.save(out, quality=95)


def critic_frames(clip: Path, folder: Path) -> list[Path]:
    """Five frames at even distances, from the first to the last."""
    folder.mkdir(parents=True, exist_ok=True)
    last_moment = ffmpeg.probe(clip) - 0.15  # just before the end, where there is always a frame
    paths = []
    for index in range(CRITIC_FRAMES):
        path = folder / f"{index + 1}.jpg"
        moment = last_moment * index / (CRITIC_FRAMES - 1)
        ffmpeg.run(
            "-ss", f"{moment:.3f}",
            "-i", clip,
            "-frames:v", 1,
            "-vf", "scale=540:-2",
            "-q:v", 3,
            path,
        )
        paths.append(path)
    return paths


def contact_sheet(frames: list[Path]) -> Path:
    """The frames side by side with their numbers, as one picture."""
    pictures = [Image.open(frame).convert("RGB") for frame in frames]
    gap = 20
    header = 50  # room above each frame for its number
    width = 384
    height = round(width * pictures[0].height / pictures[0].width)

    sheet_width = (width + gap) * len(pictures) - gap
    sheet = Image.new("RGB", (sheet_width, header + height), "white")
    draw = ImageDraw.Draw(sheet)
    font = load_font(32, 100, 700)
    for index, picture in enumerate(pictures):
        left = index * (width + gap)
        sheet.paste(picture.resize((width, height)), (left, header))
        draw.text(
            (left + width / 2, header / 2), f"Frame {index + 1}", "black", font, anchor="mm"
        )

    out = frames[0].with_name("sheet.jpg")
    sheet.save(out, quality=90)
    return out

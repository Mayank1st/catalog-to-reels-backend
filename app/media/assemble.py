"""The final edit: three clips, text, captions, voice and music become one MP4.

ffmpeg does it in one run. Its "filter graph" is a list of steps like `[in]do something[out]`, where
the names in brackets connect the steps:

    clips   -> same size and length, joined      -> [base]
    text    -> pictures shown one after another  -> [text]
    [base] and [text]                            -> [v], the finished picture

    voices  -> each at its own time, joined      -> [voice]
    music   -> quieter while the voice speaks    -> [low]
    [voice] and [low]                            -> [a], the finished sound
"""
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.media import ffmpeg
from app.media.captions import VOICE_AT, make_overlays
from app.media.stage import FPS, H, Stage, W


@dataclass
class ReelShot:
    """Everything the final edit needs to know about one shot."""

    role: str
    seconds: float
    on_screen_text: str
    stage: Stage
    clip_path: str
    voice_path: str
    words: list[dict]  # each with its start and end
    label: str | None  # a warning written on the video in fake mode


def assemble_reel(shots: list[ReelShot], price: str, music: Path, out: Path) -> None:
    temporary_path = out.with_suffix(".tmp.mp4")
    total_seconds = sum(shot.seconds for shot in shots)

    with ffmpeg.slots, tempfile.TemporaryDirectory() as folder:
        text_track = _write_text_track(shots, price, Path(folder))

        # ffmpeg numbers its inputs in this order: clips 0-2, voices 3-5, music 6, text 7
        inputs = []
        for shot in shots:
            inputs += ["-i", shot.clip_path]
        for shot in shots:
            inputs += ["-i", shot.voice_path]
        inputs += ["-stream_loop", "-1", "-i", music]  # repeat the music for ever
        inputs += ["-f", "concat", "-safe", "0", "-i", text_track]

        steps = _make_picture_steps(shots) + _make_sound_steps(shots, total_seconds)
        ffmpeg.run(
            *inputs,
            "-filter_complex", ";".join(steps),
            "-map", "[v]", "-map", "[a]",
            "-t", f"{total_seconds:.4f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart",  # a browser can start playing before all is loaded
            temporary_path,
        )
    temporary_path.replace(out)


def _write_text_track(shots: list[ReelShot], price: str, folder: Path) -> Path:
    """Save all text pictures, and a list for ffmpeg that says how long each one is shown."""
    lines = ["ffconcat version 1.0"]
    picture_number = 0
    for shot in shots:
        shown_price = None
        if shot.role == "cta":
            shown_price = price
        overlays = make_overlays(
            stage=shot.stage,
            role=shot.role,
            title=shot.on_screen_text,
            words=shot.words,
            shot_seconds=shot.seconds,
            price=shown_price,
            label=shot.label,
        )
        for overlay in overlays:
            picture_number += 1
            path = folder / f"{picture_number}.png"
            overlay.image.save(path, compress_level=1)  # large files, but fast to write
            lines.append(f"file '{path.name}'")
            lines.append(f"option framerate {FPS}")  # without this, ffmpeg uses 25 a second
            lines.append(f"duration {overlay.seconds:.4f}")

    # ffmpeg ignores the duration of the last picture, unless it is named once more
    lines.append(f"file '{path.name}'")
    lines.append(f"option framerate {FPS}")

    track = folder / "track.ffconcat"
    track.write_text("\n".join(lines))
    return track


def _make_picture_steps(shots: list[ReelShot]) -> list[str]:
    steps = []
    for index, shot in enumerate(shots):
        # A clip may be a little shorter or longer than its shot, so play it slower or faster
        stretch = shot.seconds / ffmpeg.probe(shot.clip_path)
        filters = [
            f"setpts=(PTS-STARTPTS)*{stretch:.5f}",
            f"scale={W}:{H}:force_original_aspect_ratio=increase",
            f"crop={W}:{H}",
            "setsar=1",
            f"fps={FPS}",
            # Hold the last frame if some are missing, then cut at exactly the right length
            "tpad=stop_mode=clone:stop_duration=1",
            f"trim=duration={shot.seconds:.4f}",
            "setpts=PTS-STARTPTS",
            "format=yuv420p",
        ]
        steps.append(f"[{index}:v]{','.join(filters)}[v{index}]")

    steps.append("[v0][v1][v2]concat=n=3:v=1:a=0[base]")
    steps.append(f"[7:v]fps={FPS},format=rgba[text]")
    steps.append("[base][text]overlay=eof_action=repeat:format=auto,format=yuv420p[v]")
    return steps


def _make_sound_steps(shots: list[ReelShot], total_seconds: float) -> list[str]:
    steps = []
    shot_start = 0.0
    for index, shot in enumerate(shots):
        delay = round((shot_start + VOICE_AT) * 1000)  # milliseconds
        steps.append(f"[{index + 3}:a]aresample=48000,adelay={delay}:all=1[a{index}]")
        shot_start += shot.seconds

    fade_start = total_seconds - 0.8
    steps += [
        # The three voices in one track. It is needed twice: to hear, and to control the music
        "[a0][a1][a2]amix=inputs=3:normalize=0,apad,"
        f"atrim=duration={total_seconds:.4f},asplit[voice][key]",
        # The music at half volume, with a fade at the end
        f"[6:a]aresample=48000,atrim=duration={total_seconds:.4f},volume=0.5,"
        f"afade=t=out:st={fade_start:.3f}:d=0.8[bed]",
        # Make the music quieter whenever the voice speaks
        "[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[low]",
        # Both together, at the loudness that social apps expect
        "[voice][low]amix=inputs=2:normalize=0,"
        "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]",
    ]
    return steps

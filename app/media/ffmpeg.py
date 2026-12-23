"""The ffmpeg and ffprobe programs."""
import json
import subprocess
import threading
from pathlib import Path

slots = threading.Semaphore(4)  # at most 4 heavy renders at the same time


def run(*args) -> None:
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    command += [str(arg) for arg in args]
    result = subprocess.run(command, capture_output=True, timeout=300)
    if result.returncode != 0:
        raise make_error(result.stderr)


def make_error(stderr: bytes) -> RuntimeError:
    """The end of ffmpeg's output says what went wrong."""
    text = stderr.decode(errors="replace")
    return RuntimeError(f"ffmpeg: {text[-300:]}")


def probe(path: Path) -> float:
    """Length in seconds. Raises if the file is not a readable video."""
    command = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "format=duration:stream=width",
        "-of", "json",
        str(path),
    ]
    result = subprocess.run(command, capture_output=True, timeout=60)
    info = json.loads(result.stdout or b"{}")
    if result.returncode != 0 or not info.get("streams"):
        raise RuntimeError("not a readable video file")
    return float(info["format"]["duration"])

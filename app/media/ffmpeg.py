"""The ffmpeg and ffprobe programs."""
import json
import subprocess
import threading
from pathlib import Path

slots = threading.Semaphore(4)  # renders at the same time


def run(*args, stdin=None) -> None:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], input=stdin,
                          capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(f"ffmpeg: {done.stderr.decode(errors='replace')[-300:]}")


def probe(path: Path) -> float:
    """Length in seconds. Raises if the file is not a readable video."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "format=duration:stream=width", "-of", "json", str(path)], capture_output=True, timeout=60)
    info = json.loads(out.stdout or b"{}")
    if out.returncode or not info.get("streams"):
        raise RuntimeError("not a readable video file")
    return float(info["format"]["duration"])

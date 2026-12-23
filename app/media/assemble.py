"""The final edit."""
import tempfile
from pathlib import Path

from app.media import ffmpeg
from app.media.captions import VOICE_AT, overlays
from app.media.stage import FPS, H, W


def assemble(shots: list[dict], price: str, music: Path, out: Path) -> None:
    """Three clips, text, captions, voice and music in one MP4. Each shot brings its `stage`. A `label` on a shot is burned in."""
    tmp = out.with_suffix(".tmp.mp4")
    with ffmpeg.slots, tempfile.TemporaryDirectory() as folder:
        listing = ["ffconcat version 1.0"]
        for shot in shots:
            for image, seconds in overlays(shot, price if shot["role"] == "cta" else None, shot["label"]):
                path = Path(folder) / f"{len(listing)}.png"
                image.save(path, compress_level=1)
                listing += [f"file '{path.name}'", f"option framerate {FPS}", f"duration {seconds:.4f}"]  # without the option, ffmpeg cuts at 25 a second
        listing += [f"file '{path.name}'", f"option framerate {FPS}"]  # the last entry needs repeating for its duration to count
        track = Path(folder) / "track.ffconcat"
        track.write_text("\n".join(listing))

        inputs, chain, start = [], [], 0.0
        for i, shot in enumerate(shots):
            inputs += ["-i", shot["clip"]]
            stretch = shot["seconds"] / ffmpeg.probe(shot["clip"])
            chain.append(f"[{i}:v]setpts=(PTS-STARTPTS)*{stretch:.5f},scale={W}:{H}:force_original_aspect_ratio=increase,"
                         f"crop={W}:{H},setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=1,trim=duration={shot['seconds']:.4f},"
                         f"setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
        for i, shot in enumerate(shots):
            inputs += ["-i", shot["voice"]]
            chain.append(f"[{i + 3}:a]aresample=48000,adelay={round((start + VOICE_AT) * 1000)}:all=1[a{i}]")
            start += shot["seconds"]
        inputs += ["-stream_loop", "-1", "-i", music, "-f", "concat", "-safe", "0", "-i", track]
        chain += [
            "[v0][v1][v2]concat=n=3:v=1:a=0[base]",
            f"[7:v]fps={FPS},format=rgba[text]", "[base][text]overlay=eof_action=repeat:format=auto,format=yuv420p[v]",
            f"[a0][a1][a2]amix=inputs=3:normalize=0,apad,atrim=duration={start:.4f},asplit[voice][key]",
            f"[6:a]aresample=48000,atrim=duration={start:.4f},volume=0.5,afade=t=out:st={start - 0.8:.3f}:d=0.8[bed]",
            "[bed][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350[low]",
            "[voice][low]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"]
        ffmpeg.run(*inputs, "-filter_complex", ";".join(chain), "-map", "[v]", "-map", "[a]", "-t", f"{start:.4f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp)
    tmp.replace(out)

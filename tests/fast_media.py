"""Tiny stand-ins for ffmpeg, the voice and the photo download, so tests check the rules and not the pixels."""
import io
import os
import zlib

from app.integrations import photos
from app.media import assemble, cutout, ffmpeg, frames, music, stage, voice
from PIL import Image


def install() -> None:
    def write(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(32))

    def five_frames(clip, folder):
        paths = [folder / f"{i}.jpg" for i in range(1, 6)]
        for p in paths:
            write(p)
        return paths

    def photo(url):
        out = io.BytesIO()
        Image.new("RGB", (40, 40), "#" + f"{zlib.crc32(url.encode()) % 0xFFFFFF:06x}").save(out, "PNG")
        return out.getvalue()

    stage.Stage = lambda picture, role, rank=1: None
    ffmpeg.run = lambda *args: write(args[-1])
    ffmpeg.probe = lambda path: 3.5
    frames.video_still = lambda scene, out: write(out)
    frames.cheap_clip = lambda scene, move, seconds, out: write(out)
    frames.critic_frames = five_frames
    frames.contact_sheet = lambda pictures: pictures[0]
    assemble.assemble_reel = lambda shots, price, music, out: write(out)
    voice.speak = lambda text, path: write(path) or 2.0
    voice.time_words = lambda text, path: [{"word": w, "start": 0.0, "end": 0.1} for w in text.split()]
    music.get_music = lambda: None
    cutout.cut_out = lambda photo: photo
    cutout.card = lambda photo: photo
    photos.fetch = photo

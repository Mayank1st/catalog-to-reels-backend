"""Tiny stand-ins for ffmpeg, the voice and the photo download, so tests check the rules and not the pixels."""
import io
import os
import zlib

from PIL import Image


def install(backend) -> None:
    audio, catalog, render = backend.audio, backend.catalog, backend.render

    def write(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(32))

    def frames(clip, folder):
        paths = [folder / f"{i}.jpg" for i in range(1, 6)]
        for p in paths:
            write(p)
        return paths

    def photo(url):
        out = io.BytesIO()
        Image.new("RGB", (40, 40), "#" + f"{zlib.crc32(url.encode()) % 0xFFFFFF:06x}").save(out, "PNG")
        return out.getvalue()

    render.Stage = lambda picture, role, rank=1: None
    render.ffmpeg = lambda *args: write(args[-1])
    render.probe = lambda path: 3.5
    render.video_still = lambda stage, out: write(out)
    render.cheap_clip = lambda stage, move, seconds, out: write(out)
    render.critic_frames = frames
    render.contact_sheet = lambda frames: frames[0]
    render.assemble = lambda shots, price, music, out: write(out)
    audio.speak = lambda text, path: write(path) or 2.0
    audio.time_words = lambda text, path: [{"word": w, "start": 0.0, "end": 0.1} for w in text.split()]
    audio.music_bed = lambda: None
    catalog.cut_out = lambda photo: photo
    catalog.card = lambda photo: photo
    catalog.fetch_photo = photo

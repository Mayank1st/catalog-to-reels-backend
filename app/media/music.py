"""The music bed. Generated, so there is nothing to license."""
from functools import cache
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.media.voice import RATE, save_wav


@cache
def bed() -> Path:
    """A 16-second loop written from sine waves once: soft chords, a plucked line and a light beat."""
    path = settings.data_dir / "music.wav"
    beat = 60 / 104
    t = np.arange(int(16 * RATE)) / RATE
    out = np.zeros_like(t)

    def add(start: float, length: float, wave_at, gain: float) -> None:
        i = int(start * RATE)
        s = t[: max(0, min(int(length * RATE), len(t) - i))]
        out[i:i + len(s)] += gain * wave_at(s)

    chords = [(57, 60, 64, 67), (53, 57, 60, 64), (48, 55, 60, 64), (55, 59, 62, 67)]
    hz = lambda note: 440 * 2 ** ((note - 69) / 12)
    rng = np.random.default_rng(7)
    for b in range(int(16 / beat) + 1):
        chord, at = chords[b // 4 % 4], b * beat
        if b % 4 == 0:
            for n in chord:
                add(at, beat * 4.2, lambda s, f=hz(n): np.sin(2 * np.pi * f * s) * np.minimum(1, s * 4) * np.exp(-s * 0.5), 0.07)
            add(at, beat * 3.5, lambda s, f=hz(chord[0] - 12): np.sin(2 * np.pi * f * s) * np.exp(-s * 1.2), 0.2)
        for half in (0, 0.5):
            f = hz(chord[(b * 2 + int(half * 2)) % 4] + 12)
            add(at + half * beat, 0.5, lambda s, f=f: (np.sin(2 * np.pi * f * s) + 0.3 * np.sin(4 * np.pi * f * s)) * np.exp(-s * 9), 0.07)
        add(at, 0.25, lambda s: np.sin(2 * np.pi * (45 * s + 6 * (1 - np.exp(-s * 30)))) * np.exp(-s * 14), 0.35)
        add(at + beat / 2, 0.06, lambda s: rng.standard_normal(len(s)) * np.exp(-s * 70), 0.05)
    tmp = path.with_suffix(".tmp")
    save_wav(tmp, out / np.abs(out).max() * 0.7)
    tmp.replace(path)
    return path

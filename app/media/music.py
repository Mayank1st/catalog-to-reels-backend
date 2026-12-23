"""The music under the voice. Made from sine waves, so there is nothing to license."""
from functools import cache
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.media.voice import RATE, save_wav

LENGTH = 16  # seconds; the final edit repeats it
BEAT = 60 / 104  # seconds of one beat, at 104 beats a minute
BEATS_PER_CHORD = 4

# Notes as MIDI numbers: 69 is the A of 440 Hz, and each step is a half tone
CHORDS = [
    (57, 60, 64, 67),
    (53, 57, 60, 64),
    (48, 55, 60, 64),
    (55, 59, 62, 67),
]


@cache
def get_music() -> Path:
    """Written once for each start of the app."""
    path = settings.data_dir / "music.wav"
    samples = _compose()
    loudest = np.abs(samples).max()
    temporary_path = path.with_suffix(".tmp")
    save_wav(temporary_path, samples / loudest * 0.7)
    temporary_path.replace(path)
    return path


def _compose() -> np.ndarray:
    """Beat by beat: soft chords with a bass note, a plucked melody, a kick drum and a hi-hat."""
    track = np.zeros(LENGTH * RATE)
    noise = np.random.default_rng(7)  # a fixed start, so the music is always the same

    for beat in range(int(LENGTH / BEAT) + 1):
        start = beat * BEAT
        chord = CHORDS[beat // BEATS_PER_CHORD % len(CHORDS)]

        if beat % BEATS_PER_CHORD == 0:  # a new chord
            for note in chord:
                _add(track, start, _soft_note(_get_frequency(note), BEAT * 4.2), 0.07)
            bass_note = chord[0] - 12  # one octave lower
            _add(track, start, _bass(_get_frequency(bass_note), BEAT * 3.5), 0.2)

        for half in (0, 1):  # two plucked notes in each beat, one octave higher
            note = chord[(beat * 2 + half) % 4] + 12
            _add(track, start + half * BEAT / 2, _pluck(_get_frequency(note), 0.5), 0.07)

        _add(track, start, _kick_drum(0.25), 0.35)
        _add(track, start + BEAT / 2, _hi_hat(noise, 0.06), 0.05)
    return track


def _add(track: np.ndarray, start: float, sound: np.ndarray, volume: float) -> None:
    """Mix a sound into the track. What does not fit at the end is cut off."""
    first = int(start * RATE)
    room = max(0, len(track) - first)
    sound = sound[:room]
    track[first:first + len(sound)] += volume * sound


def _get_frequency(note: int) -> float:
    return 440 * 2 ** ((note - 69) / 12)


def _get_times(seconds: float) -> np.ndarray:
    """The moment of every sample of a sound."""
    return np.arange(int(seconds * RATE)) / RATE


# Each sound is a wave times a curve: np.exp(-t * x) fades out, faster for a larger x

def _soft_note(frequency: float, seconds: float) -> np.ndarray:
    t = _get_times(seconds)
    fade_in = np.minimum(1, t * 4)
    return np.sin(2 * np.pi * frequency * t) * fade_in * np.exp(-t * 0.5)


def _bass(frequency: float, seconds: float) -> np.ndarray:
    t = _get_times(seconds)
    return np.sin(2 * np.pi * frequency * t) * np.exp(-t * 1.2)


def _pluck(frequency: float, seconds: float) -> np.ndarray:
    t = _get_times(seconds)
    wave = np.sin(2 * np.pi * frequency * t) + 0.3 * np.sin(4 * np.pi * frequency * t)
    return wave * np.exp(-t * 9)


def _kick_drum(seconds: float) -> np.ndarray:
    """A low tone that falls quickly."""
    t = _get_times(seconds)
    falling_tone = 45 * t + 6 * (1 - np.exp(-t * 30))
    return np.sin(2 * np.pi * falling_tone) * np.exp(-t * 14)


def _hi_hat(noise: np.random.Generator, seconds: float) -> np.ndarray:
    """A very short burst of noise."""
    t = _get_times(seconds)
    return noise.standard_normal(len(t)) * np.exp(-t * 70)

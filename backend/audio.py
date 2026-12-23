"""Voice (Kokoro), word timings (Whisper) and the music bed. All local and free."""
import re
import threading
import wave
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

import numpy as np

from . import config

RATE = 24000
CURRENCIES = {"CAD": "Canadian dollars", "USD": "US dollars", "AUD": "Australian dollars", "EUR": "euros", "GBP": "pounds", "INR": "rupees"}
_lock = threading.Lock()  # each model is loaded once and used by one thread at a time


@cache
def _kokoro():
    from kokoro_onnx import Kokoro
    return Kokoro(str(config.MODELS / "kokoro-v1.0.onnx"), str(config.MODELS / "voices-v1.0.bin"))


@cache
def _whisper():
    from faster_whisper import WhisperModel
    return WhisperModel("base.en", device="cpu", compute_type="int8", download_root=str(config.MODELS / "whisper"))


def save_wav(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def _spoken(text: str) -> str:
    """"CAD 200" is read as "200 Canadian dollars"."""
    return re.sub(r"\b([A-Z]{3}) (\d[\d.,]*\d|\d)", lambda m: f"{m[2]} {CURRENCIES.get(m[1], m[1])}", text)


def speak(text: str, path: Path, longest: float = 4.4) -> float:
    """Write the voice line and return its length in seconds. A long line is spoken faster."""
    for speed in (1.05, 1.3, 1.5):
        with _lock:
            samples, _ = _kokoro().create(_spoken(text), voice="af_heart", speed=speed, lang="en-us")
        loud = np.flatnonzero(np.abs(samples) > 0.01)
        samples = samples[max(0, loud[0] - 1200):loud[-1] + 3600]
        if len(samples) / RATE <= longest:
            save_wav(path, samples)
            return len(samples) / RATE
    raise RuntimeError("the voice line is too long for its shot")


def time_words(text: str, path: Path) -> list[dict]:
    """Whisper gives the times; the script gives the words, because Whisper can mishear."""
    with wave.open(str(path)) as f:
        samples = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32) / 32768
    at_16k = np.interp(np.arange(0, len(samples), RATE / 16000), np.arange(len(samples)), samples).astype(np.float32)
    with _lock:
        segments, _ = _whisper().transcribe(at_16k, language="en", word_timestamps=True)
        heard = [(w.word, w.start, w.end) for s in segments for w in s.words]
    if not heard:
        raise RuntimeError("no speech found in the voice line")
    return match_words(re.findall(r"\b[A-Z]{3} \d\S*|\S+", text), heard)  # a price is one caption word


def match_words(words: list[str], heard: list[tuple[str, float, float]]) -> list[dict]:
    """Line up the letters we know with the letters Whisper heard. Where it misheard, the time runs evenly between matches."""
    letters = lambda s: re.sub(r"\W", "", s.lower())
    said = [letters(_spoken(w)) for w in words]
    got, times = "", []
    for word, start, end in heard:
        got += letters(word)
        times += np.linspace(start, end, len(letters(word)), endpoint=False).tolist()
    known = {0: heard[0][1], sum(map(len, said)): heard[-1][2]}
    for a, b, n in SequenceMatcher(None, "".join(said), got, autojunk=False).get_matching_blocks():
        if n > 1:  # one letter alone matches by chance
            known |= {a + i: times[b + i] for i in range(n)}
    at = np.interp(np.cumsum([0, *map(len, said)]), sorted(known), [known[k] for k in sorted(known)])
    return [{"word": w, "start": round(float(a), 3), "end": round(float(b), 3)} for w, a, b in zip(words, at, at[1:])]


@cache
def music_bed() -> Path:
    """A 16-second loop written from sine waves once: soft chords, a plucked line and a light beat."""
    path = config.DATA / "music.wav"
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

"""The voice (Kokoro) and its word timings (Whisper). Both run on this computer."""
import re
import threading
import wave
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

import numpy as np

from app.core.config import settings

RATE = 24000
CURRENCIES = {"CAD": "Canadian dollars", "USD": "US dollars", "AUD": "Australian dollars", "EUR": "euros", "GBP": "pounds", "INR": "rupees"}
_lock = threading.Lock()  # each model is loaded once and used by one thread at a time


@cache
def _kokoro():
    from kokoro_onnx import Kokoro
    return Kokoro(str(settings.models_dir / "kokoro-v1.0.onnx"), str(settings.models_dir / "voices-v1.0.bin"))


@cache
def whisper():
    from faster_whisper import WhisperModel
    return WhisperModel("base.en", device="cpu", compute_type="int8", download_root=str(settings.models_dir / "whisper"))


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
        segments, _ = whisper().transcribe(at_16k, language="en", word_timestamps=True)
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

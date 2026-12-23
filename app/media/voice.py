"""The voice (Kokoro) and the time of each word (Whisper). Both run on this computer."""
import re
import threading
import wave
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path

import numpy as np

from app.core.config import settings

RATE = 24000  # samples a second, as Kokoro gives them
WHISPER_RATE = 16000  # samples a second, as Whisper wants them
SPEEDS = (1.05, 1.3, 1.5)
CURRENCIES = {
    "CAD": "Canadian dollars",
    "USD": "US dollars",
    "AUD": "Australian dollars",
    "EUR": "euros",
    "GBP": "pounds",
    "INR": "rupees",
}

_model_lock = threading.Lock()  # one thread at a time uses the models


# ---------- The two models, loaded on first use because that takes seconds ----------

@cache
def _load_kokoro():
    from kokoro_onnx import Kokoro

    model_path = settings.models_dir / "kokoro-v1.0.onnx"
    voices_path = settings.models_dir / "voices-v1.0.bin"
    return Kokoro(str(model_path), str(voices_path))


@cache
def load_whisper():
    from faster_whisper import WhisperModel

    folder = settings.models_dir / "whisper"
    return WhisperModel("base.en", device="cpu", compute_type="int8", download_root=str(folder))


# ---------- Sound files ----------

def save_wav(path: Path, samples: np.ndarray) -> None:
    """`samples` are numbers from -1 to 1. A WAV file holds whole numbers of 16 bits."""
    whole_numbers = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(whole_numbers.tobytes())


def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as file:
        data = file.readframes(file.getnframes())
    return np.frombuffer(data, "<i2").astype(np.float32) / 32768


# ---------- Text to voice ----------

def speak(text: str, path: Path, longest: float = 4.4) -> float:
    """Save the voice line and return its length in seconds. A long line is spoken faster."""
    for speed in SPEEDS:
        with _model_lock:
            samples, _ = _load_kokoro().create(
                _get_spoken_text(text), voice="af_heart", speed=speed, lang="en-us"
            )
        samples = _cut_silence(samples)
        seconds = len(samples) / RATE
        if seconds <= longest:
            save_wav(path, samples)
            return seconds
    raise RuntimeError("the voice line is too long for its shot")


def _get_spoken_text(text: str) -> str:
    """"CAD 200" is read as "200 Canadian dollars"."""

    def say_price(match: re.Match) -> str:
        currency = match.group(1)
        amount = match.group(2)
        return f"{amount} {CURRENCIES.get(currency, currency)}"

    return re.sub(r"\b([A-Z]{3}) (\d[\d.,]*\d|\d)", say_price, text)


def _cut_silence(samples: np.ndarray) -> np.ndarray:
    """Remove the silence at both ends, but keep a short breath."""
    loud = np.flatnonzero(np.abs(samples) > 0.01)
    start = max(0, loud[0] - 1200)  # 0.05 s before the first sound
    end = loud[-1] + 3600  # 0.15 s after the last one
    return samples[start:end]


# ---------- When is each word spoken? ----------

def time_words(text: str, path: Path) -> list[dict]:
    """Whisper gives the times. Our own text gives the words, because Whisper can mishear."""
    samples = _change_rate(_read_wav(path))
    heard = []
    with _model_lock:
        segments, _ = load_whisper().transcribe(samples, language="en", word_timestamps=True)
        for segment in segments:
            for word in segment.words:
                heard.append((word.word, word.start, word.end))
    if not heard:
        raise RuntimeError("no speech found in the voice line")

    words = re.findall(r"\b[A-Z]{3} \d\S*|\S+", text)  # a price like "CAD 200" is one caption word
    return match_words(words, heard)


def _change_rate(samples: np.ndarray) -> np.ndarray:
    """From 24,000 to 16,000 samples a second."""
    old_positions = np.arange(len(samples))
    new_positions = np.arange(0, len(samples), RATE / WHISPER_RATE)
    return np.interp(new_positions, old_positions, samples).astype(np.float32)


def match_words(words: list[str], heard: list[tuple[str, float, float]]) -> list[dict]:
    """Give each of our words a start and an end.

    We compare letters, not words, so one misheard word does not move the others:
    1. Whisper's words give a time to every letter it heard.
    2. Letters that are the same in our text take over that time.
    3. Letters in between, which Whisper misheard, get times at even distances.
    """
    heard_letters, heard_times = _get_letter_times(heard)
    our_letters = [_keep_letters(_get_spoken_text(word)) for word in words]
    our_text = "".join(our_letters)

    # Position in our text -> time. The start and the end are always known
    known_times = {0: heard[0][1], len(our_text): heard[-1][2]}
    matcher = SequenceMatcher(None, our_text, heard_letters, autojunk=False)
    for block in matcher.get_matching_blocks():
        if block.size <= 1:  # one letter alone matches by chance
            continue
        for offset in range(block.size):
            known_times[block.a + offset] = heard_times[block.b + offset]

    # The position in our text where each word starts, and where the last one ends
    borders = [0]
    for letters in our_letters:
        borders.append(borders[-1] + len(letters))

    known_positions = sorted(known_times)
    times = [known_times[position] for position in known_positions]
    border_times = np.interp(borders, known_positions, times)

    timed_words = []
    for index, word in enumerate(words):
        timed_word = {
            "word": word,
            "start": round(float(border_times[index]), 3),
            "end": round(float(border_times[index + 1]), 3),
        }
        timed_words.append(timed_word)
    return timed_words


def _get_letter_times(heard: list[tuple[str, float, float]]) -> tuple[str, list[float]]:
    """All letters Whisper heard, and a time for each: spread evenly over their word."""
    all_letters = ""
    all_times = []
    for word, start, end in heard:
        letters = _keep_letters(word)
        all_letters += letters
        all_times += np.linspace(start, end, len(letters), endpoint=False).tolist()
    return all_letters, all_times


def _keep_letters(text: str) -> str:
    """Lower case, without spaces and punctuation."""
    return re.sub(r"\W", "", text.lower())

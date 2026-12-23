"""Settings. Values come from the environment, then from .env."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        name, sep, value = line.partition("=")
        if sep and not name.lstrip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


MODE = os.environ.get("AI_MODE") or "fake"  # "fake" or "live"
if MODE not in ("fake", "live"):
    raise SystemExit("AI_MODE must be fake or live")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
HF_TOKEN = os.environ.get("HF_TOKEN", "")
# Any OpenAI-compatible service. Leave a REASONING value empty in .env to not send it.
LLM_BASE_URL = os.environ.get("LLM_BASE_URL") or "https://api.groq.com/openai/v1"  # no slash at the end
TEXT_MODEL = os.environ.get("TEXT_MODEL") or "openai/gpt-oss-120b"  # planner, budget
VISION_MODEL = os.environ.get("VISION_MODEL") or "qwen/qwen3.8-27b"  # director, critic
TEXT_REASONING = os.environ.get("TEXT_REASONING", "low")
VISION_REASONING = os.environ.get("VISION_REASONING", "none")

DATA = Path(os.environ.get("DATA_DIR") or ROOT / "data")
MODELS = ROOT / "models"
FAKE_DELAY = float(os.environ.get("FAKE_DELAY") or 1.0)

# Free limits, kept below what the providers allow
VIDEO_UNITS_PER_DAY = _int("VIDEO_UNITS_PER_DAY", 270)  # GPU-seconds; Hugging Face gives 300
TOKENS_PER_DAY = _int("TOKENS_PER_DAY", 195_000)  # for each model; Groq gives 200K a day and 8K a minute
TOKENS_PER_MINUTE = _int("TOKENS_PER_MINUTE", 7_800)  # the text model
# Half of what Groq gives: its docs count 2,048 tokens for any picture, and we cannot see which number its limiter uses
VISION_TOKENS_PER_MINUTE = _int("VISION_TOKENS_PER_MINUTE", 4_000)

CLIP_UNITS = 45  # GPU-seconds one 3.5 s clip reserves
CLIP_SECONDS = 3.5
VIDEO_SHOTS_PER_BATCH = 3
VIDEO_REDOS_PER_BATCH = 2
MAX_ATTEMPTS = 3

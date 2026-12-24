"""Settings. Values come from the environment, then from .env."""
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    ai_mode: Literal["fake", "live"] = "fake"
    groq_api_key: str = ""
    hf_token: str = ""

    # Groq, or any service with the same API. Leave a REASONING value empty in .env to not send it.
    llm_base_url: str = "https://api.groq.com/openai/v1"  # no slash at the end
    text_model: str = "openai/gpt-oss-120b"  # planner, budget
    vision_model: str = "qwen/qwen3.8-27b"  # director, critic
    text_reasoning: str = "low"
    vision_reasoning: str = "none"

    database_url: str = f"sqlite:///{ROOT / 'db.sqlite'}"
    data_dir: Path = ROOT / "data"  # photos, clips and finished reels
    fake_delay: float = 1.0

    # Free limits, kept below what the providers allow
    video_units_per_day: int = 270  # GPU-seconds; Hugging Face gives 300
    tokens_per_day: int = 195_000  # for each model; Groq gives 200K a day and 8K a minute
    tokens_per_minute: int = 7_800  # the text model
    # Half of what Groq gives: its docs count 2,048 tokens for any picture, and we cannot see which number its limiter uses
    # Room for one critic call or two director calls. Seen live: Groq refuses the third director call
    vision_tokens_per_minute: int = 5_300

    # The app's own rules. Not in .env.example, because they are not meant to change between machines
    critic_units: int = 5_000  # tokens one critic call takes from the day's limit, about
    clip_units: int = 45  # GPU-seconds one 3.5 s clip reserves
    clip_seconds: float = 3.5
    video_shots_per_batch: int = 3
    sure_video_shots_per_batch: int = 2  # the best shots get a clip whatever their score
    video_redos_per_batch: int = 2
    max_attempts: int = 3

    @field_validator("*", mode="before")
    @classmethod
    def empty_means_default(cls, value, info):
        if value == "" and not info.field_name.endswith("_reasoning"):
            return cls.model_fields[info.field_name].default
        return value

    @property
    def models_dir(self) -> Path:
        return ROOT / "models"


settings = Settings()

from pydantic import BaseModel, Field


class ProviderQuota(BaseModel):
    provider: str
    label: str
    unit: str
    limit: int | float
    used: int | float
    reserved: int | float
    left: int | float
    clips_left: int | None = Field(description="Only for video")
    checks_left: int | None = Field(description="Critic calls left. Only for the model that sees pictures")
    resets_at: str | None = Field(
        description="When the oldest use of the last 24 hours stops counting"
    )


class QuotaResponse(BaseModel):
    providers: list[ProviderQuota]

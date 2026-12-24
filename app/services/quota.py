"""What is left of the two scarce daily allowances: video, and the model that sees pictures."""
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app import integrations
from app.core import clock
from app.core.config import settings
from app.repositories import ai_call as ai_call_repository
from app.schemas.quota import ProviderQuota, QuotaResponse
from app.services.ledger import ONE_DAY


def get_quota(db: Session) -> QuotaResponse:
    video_model = integrations.video_model(settings.ai_mode)
    video_quota = _get_provider_quota(db, video_model)
    video_quota.clips_left = int(video_quota.left // settings.clip_units)

    vision_model = integrations.text_model(settings.ai_mode, vision=True)
    vision_quota = _get_provider_quota(db, vision_model)

    vision_quota.checks_left = int(vision_quota.left // settings.critic_units)

    return QuotaResponse(providers=[video_quota, vision_quota])


def _get_provider_quota(db: Session, model) -> ProviderQuota:
    one_day_ago = clock.from_now(-ONE_DAY)
    usage = ai_call_repository.get_usage_since(db, model.model, one_day_ago)
    limit = model.limits.per_day

    resets_at = None
    if usage.oldest is not None:
        oldest = datetime.fromisoformat(usage.oldest)
        resets_at = clock.stamp(oldest + timedelta(days=1))

    return ProviderQuota(
        provider=model.provider,
        label=model.label,
        unit=model.limits.unit,
        limit=limit,
        used=usage.booked - usage.reserved,
        reserved=usage.reserved,
        left=max(0, limit - usage.booked),
        clips_left=None,
        checks_left=None,
        resets_at=resets_at,
    )

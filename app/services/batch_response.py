"""Puts everything about one batch into one reply: reels, their shots, and the critic's results."""
from typing import Sequence

from sqlalchemy import Row
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Batch, CriticResult, Product, Reel, Shot
from app.repositories import reel as reel_repository
from app.schemas.batch import BatchResponse
from app.schemas.reel import ReelResponse
from app.schemas.shot import CriticResultResponse, ShotColumns, ShotResponse
from app.services.catalog import build_product_response

FRAMES_PER_CLIP = 5
CriticRows = Sequence[Row[tuple[CriticResult, Shot]]]


def build_batch_response(db: Session, batch: Batch) -> BatchResponse:
    # Four queries for the whole batch, instead of new ones for every reel and shot
    reels = reel_repository.get_reels(db, batch.brand_id, batch.id)
    products = reel_repository.get_products_of_batch(db, batch.brand_id, batch.id)
    shots = reel_repository.get_all_shot_versions(db, batch.brand_id, batch.id)
    critic_rows = reel_repository.get_critic_results(db, batch.brand_id, batch.id)

    products_by_id = {product.id: product for product in products}
    reel_responses = []
    for reel in reels:
        product = products_by_id[reel.product_id]
        reel_responses.append(_build_reel_response(reel, product, shots, critic_rows))

    return BatchResponse(
        id=str(batch.id),
        mode=batch.mode,
        state=batch.state,
        error=batch.error,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        reels=reel_responses,
    )


def _build_reel_response(
    reel: Reel, product: Product, shots: Sequence[Shot], critic_rows: CriticRows
) -> ReelResponse:
    shot_responses = []
    start_seconds = 0
    for shot in _get_latest_shots(reel, shots):
        shot_responses.append(_build_shot_response(shot, start_seconds, critic_rows))
        start_seconds += shot.seconds  # the next shot starts where this one ends

    video_url = None
    download_url = None
    if reel.file_path:
        video_url = f"/api/reels/{reel.id}/video?v={reel.file_version}"
        download_url = f"{video_url}&download=1"

    return ReelResponse(
        id=str(reel.id),
        rank=reel.rank,
        reason=reel.reason,
        state=reel.state,
        error=reel.error,
        product=build_product_response(product),
        redoing=reel.redoing,
        video_url=video_url,
        download_url=download_url,
        shots=shot_responses,
    )


def _get_latest_shots(reel: Reel, shots: Sequence[Shot]) -> list[Shot]:
    """The newest version of each position, in order."""
    latest_by_position = {}
    for shot in shots:  # the oldest version comes first, so a newer one replaces it
        if shot.reel_id == reel.id:
            latest_by_position[shot.position] = shot
    return [latest_by_position[position] for position in sorted(latest_by_position)]


def _build_shot_response(
    shot: Shot, start_seconds: float, critic_rows: CriticRows
) -> ShotResponse:
    critic_results = []
    for critic_result, checked_shot in critic_rows:
        is_same_reel = checked_shot.reel_id == shot.reel_id
        is_same_position = checked_shot.position == shot.position
        if is_same_reel and is_same_position:  # also of earlier versions
            critic_results.append(_build_critic_response(critic_result, checked_shot))

    columns = ShotColumns.model_validate(shot).model_dump()
    return ShotResponse(
        id=str(shot.id),
        **columns,
        max_attempts=settings.max_attempts,
        start_seconds=round(start_seconds, 3),
        critic_results=critic_results,
    )


def _build_critic_response(critic_result: CriticResult, shot: Shot) -> CriticResultResponse:
    frame_urls = []
    for number in range(1, FRAMES_PER_CLIP + 1):
        frame_urls.append(f"/api/critic-results/{critic_result.id}/frames/{number}")

    return CriticResultResponse(
        id=str(critic_result.id),
        version=shot.version,
        attempt=critic_result.attempt,
        clip_kind=critic_result.clip_kind,
        verdict=critic_result.verdict,
        shape_ok=critic_result.shape_ok,
        colour_ok=critic_result.colour_ok,
        logo_text_ok=critic_result.logo_text_ok,
        added_objects=critic_result.added_objects,
        issue=critic_result.issue,
        checked_at=critic_result.checked_at,
        frame_urls=frame_urls,
    )

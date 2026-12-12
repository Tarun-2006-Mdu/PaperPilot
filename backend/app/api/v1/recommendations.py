from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.database.database import get_db
from app.database.models import User
from app.schemas.analysis import RecommendationResponse, RecommendationSearchRequest
from app.services.recommendation_service import RecommendationService

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.get("/{paper_id}", response_model=RecommendationResponse)
async def get_recommendations_for_paper(
    paper_id: str,
    limit: int = 10,
    open_access_only: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RecommendationResponse:
    service = RecommendationService()
    try:
        items = await service.recommend_for_paper(
            db,
            current_user,
            paper_id,
            limit=min(max(limit, 1), 30),
            open_access_only=open_access_only,
        )
        return RecommendationResponse(source_paper_id=paper_id, recommendations=items)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)


@router.post("/search", response_model=RecommendationResponse)
async def search_recommendations(
    payload: RecommendationSearchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RecommendationResponse:
    service = RecommendationService()
    if payload.paper_id:
        try:
            items = await service.recommend_for_paper(
                db,
                current_user,
                payload.paper_id,
                limit=payload.limit,
                open_access_only=payload.open_access_only,
            )
            return RecommendationResponse(
                source_paper_id=payload.paper_id,
                query=payload.query,
                recommendations=items,
            )
        except PaperPilotError as exc:
            raise_http_from_app_error(exc)

    items = await service.recommend_by_query(
        db,
        payload.query,
        limit=payload.limit,
        open_access_only=payload.open_access_only,
    )
    return RecommendationResponse(query=payload.query, recommendations=items)

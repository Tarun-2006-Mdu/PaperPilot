from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database.database import get_db
from app.database.models import ResearchSearch, User
from app.schemas.research import (
    ResearchHistoryItem,
    ResearchSearchRequest,
    ResearchSearchResponse,
)
from app.services.search_service import SearchService

router = APIRouter(prefix="/research", tags=["Research Discovery"])


@router.post("/search", response_model=ResearchSearchResponse)
async def search_research_papers(
    payload: ResearchSearchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ResearchSearchResponse:
    service = SearchService()
    return await service.execute_search(db, current_user, payload)


@router.get("/history", response_model=list[ResearchHistoryItem])
async def get_search_history(
    limit: int = 20,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ResearchHistoryItem]:
    rows = (
        await db.execute(
            select(ResearchSearch)
            .where(ResearchSearch.user_id == current_user.id)
            .order_by(ResearchSearch.created_at.desc())
            .limit(min(max(limit, 1), 100))
        )
    ).scalars().all()
    return [
        ResearchHistoryItem(
            id=r.id,
            query=r.query,
            providers_used=r.providers_used or [],
            total_results=r.total_results,
            provider_errors=r.provider_errors or {},
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/{research_id}")
async def get_research_detail(
    research_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    row = (
        await db.execute(
            select(ResearchSearch).where(
                ResearchSearch.id == research_id,
                ResearchSearch.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research search not found.")
    return {
        "id": row.id,
        "query": row.query,
        "filters": row.filters,
        "providers_used": row.providers_used,
        "total_results": row.total_results,
        "result_paper_ids": row.result_paper_ids,
        "provider_errors": row.provider_errors,
        "created_at": row.created_at,
    }

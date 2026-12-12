from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.database.database import get_db
from app.database.models import PaperComparison, User
from app.schemas.analysis import ComparisonRequest, ComparisonResponse
from app.services.comparison_service import ComparisonService

router = APIRouter(prefix="/comparison", tags=["Paper Comparison"])


def _to_response(comp: PaperComparison) -> ComparisonResponse:
    matrix: dict[str, Any] = comp.comparison_matrix if isinstance(comp.comparison_matrix, dict) else {}
    raw_meta = matrix.get("meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    return ComparisonResponse(
        id=comp.id,
        title=comp.title,
        paper_ids=comp.paper_ids,
        comparison_matrix=comp.comparison_matrix,
        narrative_analysis=comp.narrative_analysis,
        comparable_metrics=comp.comparable_metrics,
        warnings=comp.warnings,
        citations=comp.citations,
        narrative_source=str(meta.get("narrative_source") or "llm"),
        llm_quota_exceeded=bool(meta.get("llm_quota_exceeded", False)),
        retry_recommended=bool(meta.get("retry_recommended", False)),
        fallback_notice=meta.get("fallback_notice"),
        created_at=comp.created_at,
    )


@router.post("", response_model=ComparisonResponse, status_code=status.HTTP_201_CREATED)
async def create_comparison(
    payload: ComparisonRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ComparisonResponse:
    service = ComparisonService()
    try:
        comp = await service.compare_papers(
            db, current_user, payload.paper_ids, title=payload.title
        )
        return _to_response(comp)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)


@router.get("", response_model=list[ComparisonResponse])
async def list_comparisons(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ComparisonResponse]:
    rows = (
        await db.execute(
            select(PaperComparison)
            .where(PaperComparison.user_id == current_user.id)
            .order_by(PaperComparison.created_at.desc())
            .limit(20)
        )
    ).scalars().all()
    return [_to_response(r) for r in rows]


@router.get("/{comparison_id}", response_model=ComparisonResponse)
async def get_comparison(
    comparison_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ComparisonResponse:
    comp = (
        await db.execute(
            select(PaperComparison).where(
                PaperComparison.id == comparison_id,
                PaperComparison.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if comp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comparison not found.")
    return _to_response(comp)


@router.post("/{comparison_id}/retry-narrative", response_model=ComparisonResponse)
async def retry_comparison_narrative(
    comparison_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ComparisonResponse:
    comp = (
        await db.execute(
            select(PaperComparison).where(
                PaperComparison.id == comparison_id,
                PaperComparison.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if comp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comparison not found.")
    service = ComparisonService()
    try:
        updated = await service.retry_narrative(db, comp)
        return _to_response(updated)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.database.database import get_db
from app.database.models import ResearchReport, User
from app.schemas.analysis import ReportGenerateRequest, ReportResponse
from app.services.report_service import ReportService

router = APIRouter(prefix="/reports", tags=["Reports"])


def _to_response(report: ResearchReport) -> ReportResponse:
    return ReportResponse(
        id=report.id,
        title=report.title,
        report_type=report.report_type,
        research_topic=report.research_topic,
        paper_ids=report.paper_ids,
        file_size_bytes=report.file_size_bytes,
        created_at=report.created_at,
    )


@router.post("/generate", response_model=ReportResponse, status_code=status.HTTP_201_CREATED)
async def generate_report(
    payload: ReportGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportResponse:
    service = ReportService()
    try:
        report = await service.generate_pdf_report(
            db,
            current_user,
            title=payload.title,
            report_type=payload.report_type,
            paper_ids=payload.paper_ids,
            research_topic=payload.research_topic,
            comparison_id=payload.comparison_id,
        )
        return _to_response(report)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)


@router.get("", response_model=list[ReportResponse])
async def list_reports(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReportResponse]:
    rows = (
        await db.execute(
            select(ResearchReport)
            .where(ResearchReport.user_id == current_user.id)
            .order_by(ResearchReport.created_at.desc())
            .limit(30)
        )
    ).scalars().all()
    return [_to_response(r) for r in rows]


@router.get("/{report_id}/download")
async def download_report(
    report_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    report = (
        await db.execute(
            select(ResearchReport).where(
                ResearchReport.id == report_id,
                ResearchReport.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    path = Path(report.file_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report PDF file missing.")
    return FileResponse(
        path=str(path),
        media_type="application/pdf",
        filename=f"{report.title[:50].replace(' ', '_')}.pdf",
    )

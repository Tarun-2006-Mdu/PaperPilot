from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    analysis,
    auth,
    comparison,
    papers,
    rag,
    recommendations,
    reports,
    research,
    settings,
    workflows,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(research.router)
api_router.include_router(papers.router)
api_router.include_router(analysis.router)
api_router.include_router(rag.router)
api_router.include_router(comparison.router)
api_router.include_router(recommendations.router)
api_router.include_router(reports.router)
api_router.include_router(settings.router)
api_router.include_router(workflows.router)

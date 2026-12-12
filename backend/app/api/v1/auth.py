from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import create_access_token, hash_password, verify_password
from app.database.database import get_db
from app.database.models import (
    Paper,
    PaperSummary,
    ResearchSearch,
    ResearchTopic,
    UploadedDocument,
    User,
)
from app.schemas.auth import (
    DashboardStatsResponse,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
logger = get_logger(__name__)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    email_normalized = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == email_normalized))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email_normalized,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    settings = get_settings()
    token = create_access_token(subject=user.id)
    logger.info("user_registered", user_id=user.id)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login_user(
    payload: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    email_normalized = payload.email.strip().lower()
    res = await db.execute(select(User).where(User.email == email_normalized))
    user = res.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        logger.warning("user_login_failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        )

    settings = get_settings()
    token = create_access_token(subject=user.id)
    logger.info("user_logged_in", user_id=user.id)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.get("/dashboard", response_model=DashboardStatsResponse)
async def get_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardStatsResponse:
    papers_count = (await db.execute(select(func.count(Paper.id)))).scalar_one()
    analyzed_count = (await db.execute(select(func.count(PaperSummary.id)))).scalar_one()
    docs_count = (
        await db.execute(
            select(func.count(UploadedDocument.id)).where(UploadedDocument.user_id == current_user.id)
        )
    ).scalar_one()
    topics_count = (await db.execute(select(func.count(ResearchTopic.id)))).scalar_one()

    recent_searches_rows = (
        await db.execute(
            select(ResearchSearch)
            .where(ResearchSearch.user_id == current_user.id)
            .order_by(ResearchSearch.created_at.desc())
            .limit(6)
        )
    ).scalars().all()

    recent_summaries_rows = (
        await db.execute(
            select(PaperSummary, Paper)
            .join(Paper, Paper.id == PaperSummary.paper_id)
            .order_by(PaperSummary.created_at.desc())
            .limit(6)
        )
    ).all()

    # Build activity timeline from recent searches & documents
    timeline_map: dict[str, dict] = {}
    for item in recent_searches_rows:
        day = item.created_at.strftime("%Y-%m-%d")
        bucket = timeline_map.setdefault(day, {"date": day, "searches": 0, "analyses": 0})
        bucket["searches"] += 1
    for summary, _paper in recent_summaries_rows:
        day = summary.created_at.strftime("%Y-%m-%d")
        bucket = timeline_map.setdefault(day, {"date": day, "searches": 0, "analyses": 0})
        bucket["analyses"] += 1

    return DashboardStatsResponse(
        total_papers_discovered=int(papers_count),
        total_papers_analyzed=int(analyzed_count),
        total_uploaded_documents=int(docs_count),
        total_research_topics=int(topics_count),
        recent_searches=[
            {
                "id": s.id,
                "query": s.query,
                "total_results": s.total_results,
                "providers_used": s.providers_used,
                "created_at": s.created_at.isoformat(),
            }
            for s in recent_searches_rows
        ],
        recent_analyzed_papers=[
            {
                "summary_id": summary.id,
                "paper_id": paper.id,
                "title": paper.title,
                "publication_year": paper.publication_year,
                "summary_format": summary.summary_format,
                "created_at": summary.created_at.isoformat(),
            }
            for summary, paper in recent_summaries_rows
        ],
        activity_timeline=sorted(timeline_map.values(), key=lambda x: x["date"]),
    )

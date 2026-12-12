from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.database.models import Paper, ResearchSearch, ResearchTopic, User
from app.database.repositories.paper_repo import PaperRepository
from app.providers.base_provider import PaperSearchQuery
from app.providers.provider_manager import ProviderManager
from app.schemas.research import (
    AuthorSchema,
    PaperResponse,
    ResearchSearchRequest,
    ResearchSearchResponse,
)

logger = get_logger(__name__)


def paper_orm_to_response(
    paper: Paper,
    *,
    relevance_score: float | None = None,
    relevance_explanation: str | None = None,
) -> PaperResponse:
    return PaperResponse(
        id=paper.id,
        title=paper.title,
        abstract=paper.abstract,
        authors=[
            AuthorSchema(**a) if isinstance(a, dict) else AuthorSchema(name=str(a))
            for a in (paper.authors_json or [])
        ],
        publication_year=paper.publication_year,
        publication_date=paper.publication_date,
        venue=paper.venue,
        publication_type=paper.publication_type,
        research_domain=paper.research_domain,
        doi=paper.doi,
        arxiv_id=paper.arxiv_id,
        semantic_scholar_id=paper.semantic_scholar_id,
        openalex_id=paper.openalex_id,
        citation_count=paper.citation_count,
        reference_count=paper.reference_count,
        is_open_access=paper.is_open_access,
        pdf_url=paper.pdf_url,
        landing_url=paper.landing_url,
        license_info=paper.license_info,
        source_providers=paper.source_providers or [],
        relevance_score=relevance_score,
        relevance_explanation=relevance_explanation,
        created_at=paper.created_at,
    )


def _suggest_alternative_queries(query: str) -> list[str]:
    tokens = [t for t in query.strip().split() if len(t) > 2]
    suggestions: list[str] = []
    if len(tokens) > 2:
        suggestions.append(" ".join(tokens[:2]))
        suggestions.append(" ".join(tokens[-2:]))
    if query.strip():
        suggestions.append(f"{query.strip()} survey")
        suggestions.append(f"{query.strip()} benchmark")
    return list(dict.fromkeys(suggestions))[:4]


class SearchService:
    """Orchestrates academic search, persistence, history, and pagination."""

    def __init__(self, provider_manager: ProviderManager | None = None) -> None:
        self.provider_manager = provider_manager or ProviderManager()

    async def execute_search(
        self,
        db: AsyncSession,
        user: User,
        req: ResearchSearchRequest,
    ) -> ResearchSearchResponse:
        provider_query = PaperSearchQuery(
            query=req.query,
            keywords=req.keywords or [],
            author=req.author,
            year_from=req.year_from,
            year_to=req.year_to,
            research_domain=req.research_domain,
            venue=req.venue,
            publication_type=req.publication_type,
            open_access_only=req.open_access_only,
            limit=max(req.page_size * 2, 25),
            offset=0,
        )

        ranked_papers, queried, errors = await self.provider_manager.search(
            provider_query,
            requested_providers=list(req.providers) if req.providers else None,
            sort_by=req.sort_by,
        )

        repo = PaperRepository(db)
        persisted_responses: list[PaperResponse] = []
        persisted_ids: list[str] = []

        for np_paper in ranked_papers:
            paper_orm = await repo.upsert_paper(np_paper.to_dict())
            persisted_ids.append(paper_orm.id)
            persisted_responses.append(
                paper_orm_to_response(
                    paper_orm,
                    relevance_score=np_paper.relevance_score,
                    relevance_explanation=np_paper.relevance_explanation,
                )
            )

        # Save topic & search history
        topic_exists = (
            await db.execute(
                select(ResearchTopic).where(ResearchTopic.name == req.query.strip()).limit(1)
            )
        ).scalar_one_or_none()
        if topic_exists is None:
            db.add(
                ResearchTopic(
                    user_id=user.id,
                    name=req.query.strip()[:255],
                    domain=req.research_domain,
                    keywords=req.keywords or [],
                )
            )

        search_record = ResearchSearch(
            user_id=user.id,
            query=req.query.strip(),
            filters=req.model_dump(exclude={"query"}),
            providers_used=queried,
            total_results=len(persisted_responses),
            result_paper_ids=persisted_ids,
            provider_errors=errors,
        )
        db.add(search_record)
        await db.commit()
        await db.refresh(search_record)

        start_idx = (req.page - 1) * req.page_size
        end_idx = start_idx + req.page_size
        paged_results = persisted_responses[start_idx:end_idx]

        logger.info(
            "research_search_completed",
            research_id=search_record.id,
            total_results=len(persisted_responses),
            providers=queried,
            error_count=len(errors),
        )

        return ResearchSearchResponse(
            research_id=search_record.id,
            query=req.query,
            total_results=len(persisted_responses),
            page=req.page,
            page_size=req.page_size,
            providers_queried=queried,
            provider_errors=errors,
            suggested_queries=_suggest_alternative_queries(req.query) if not persisted_responses else [],
            results=paged_results,
        )

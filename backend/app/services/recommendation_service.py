from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFoundError
from app.core.logging import get_logger
from app.database.models import Paper, PaperRecommendation, User
from app.providers.base_provider import PaperSearchQuery
from app.providers.provider_manager import ProviderManager
from app.rag.embeddings import EmbeddingService
from app.schemas.analysis import RecommendedPaperItem

logger = get_logger(__name__)


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def _lexical_sim(text_a: str, text_b: str) -> float:
    a_set = {w for w in text_a.lower().split() if len(w) > 3}
    b_set = {w for w in text_b.lower().split() if len(w) > 3}
    if not a_set or not b_set:
        return 0.0
    return len(a_set & b_set) / math.sqrt(len(a_set) * len(b_set))


class RecommendationService:
    """
    Recommends related academic papers using SentenceTransformer semantic similarity,
    keywords, authors, publication year, domain, citations, and open-access availability.
    """

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        provider_manager: ProviderManager | None = None,
    ) -> None:
        self.embedding_service = embedding_service or EmbeddingService()
        self.provider_manager = provider_manager or ProviderManager()

    def _compute_similarity(self, source_text: str, candidate_text: str) -> float:
        try:
            vecs = self.embedding_service.embed_texts([source_text, candidate_text])
            if len(vecs) == 2:
                return _cosine_similarity(vecs[0], vecs[1])
        except Exception as exc:
            logger.debug("recommendation_embedding_fallback", error=str(exc))
        return _lexical_sim(source_text, candidate_text)

    @staticmethod
    def _categorize_and_explain(
        source: Paper | None,
        candidate: dict[str, Any],
        sim_score: float,
    ) -> tuple[str, str]:
        reasons: list[str] = []
        category = "similar_research"

        cand_year = candidate.get("publication_year")
        src_year = source.publication_year if source else None
        if cand_year and (not src_year or cand_year >= src_year) and cand_year >= 2023:
            category = "recent_research"
            reasons.append(f"Recent publication ({cand_year})")

        src_authors = {
            str(a.get("name") or "").lower()
            for a in ((source.authors_json or []) if source else [])
            if a.get("name")
        }
        cand_authors = {
            str((a.get("name") or "") if isinstance(a, dict) else a).lower()
            for a in (candidate.get("authors") or [])
        }
        shared_authors = src_authors & cand_authors
        if shared_authors:
            reasons.append("Shared author overlap")

        src_kw = {k.lower() for k in ((source.keywords or []) if source else [])}
        cand_kw = {k.lower() for k in (candidate.get("keywords") or [])}
        shared_kw = src_kw & cand_kw
        if shared_kw:
            reasons.append(f"Shared topics: {', '.join(sorted(shared_kw)[:3])}")

        cand_abs = (candidate.get("abstract") or "").lower()
        if any(term in cand_abs for term in ("benchmark", "architecture", "algorithm", "framework")):
            if category == "similar_research":
                category = "related_methodology"
            reasons.append("Related methodology or framework")

        if candidate.get("is_open_access") and candidate.get("pdf_url"):
            reasons.append("Legally accessible open-access PDF available")

        if not reasons:
            reasons.append(f"Semantic similarity score {sim_score:.2f} with query/abstract")

        return category, "; ".join(reasons)

    async def recommend_for_paper(
        self,
        db: AsyncSession,
        user: User | None,
        paper_id: str,
        *,
        limit: int = 10,
        open_access_only: bool = False,
    ) -> list[RecommendedPaperItem]:
        source = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one_or_none()
        if source is None:
            raise ResourceNotFoundError("Paper", paper_id)

        source_text = f"{source.title}. {source.abstract or ''}".strip()

        # Gather candidates from existing library + live OpenAlex/arXiv discovery
        db_candidates = (
            await db.execute(select(Paper).where(Paper.id != paper_id).limit(40))
        ).scalars().all()

        candidate_dicts: list[dict[str, Any]] = [
            {
                "id": p.id,
                "title": p.title,
                "abstract": p.abstract,
                "authors": p.authors_json or [],
                "publication_year": p.publication_year,
                "venue": p.venue,
                "doi": p.doi,
                "citation_count": p.citation_count,
                "is_open_access": p.is_open_access,
                "pdf_url": p.pdf_url,
                "landing_url": p.landing_url,
                "keywords": p.keywords or [],
                "source_providers": p.source_providers or [],
            }
            for p in db_candidates
        ]

        # Also query OpenAlex + arXiv for fresh related research if available
        try:
            live_results, _, _ = await self.provider_manager.search(
                PaperSearchQuery(
                    query=source.title[:180],
                    keywords=(source.keywords or [])[:3],
                    open_access_only=open_access_only,
                    limit=10,
                ),
                requested_providers=["openalex", "arxiv"],
            )
            existing_titles = {c["title"].lower().strip() for c in candidate_dicts}
            existing_titles.add(source.title.lower().strip())
            for np_p in live_results:
                if np_p.title.lower().strip() not in existing_titles:
                    d = np_p.to_dict()
                    d["id"] = None
                    candidate_dicts.append(d)
                    existing_titles.add(np_p.title.lower().strip())
        except Exception as exc:
            logger.warning("live_recommendation_search_failed", error=str(exc))

        if open_access_only:
            candidate_dicts = [c for c in candidate_dicts if c.get("is_open_access") and c.get("pdf_url")]

        scored: list[tuple[float, dict[str, Any]]] = []
        for cand in candidate_dicts:
            cand_text = f"{cand.get('title', '')}. {cand.get('abstract') or ''}".strip()
            sim = self._compute_similarity(source_text, cand_text)
            oa_boost = 0.05 if cand.get("is_open_access") and cand.get("pdf_url") else 0.0
            final_score = round(min(1.0, sim + oa_boost), 4)
            scored.append((final_score, cand))

        scored.sort(key=lambda x: x[0], reverse=True)
        items: list[RecommendedPaperItem] = []

        for score, cand in scored[:limit]:
            category, reason = self._categorize_and_explain(source, cand, score)
            if cand.get("id"):
                db.add(
                    PaperRecommendation(
                        user_id=user.id if user else None,
                        source_paper_id=source.id,
                        recommended_paper_id=cand["id"],
                        category=category,
                        similarity_score=score,
                        reason=reason,
                    )
                )
            items.append(
                RecommendedPaperItem(
                    paper=cand,
                    category=category,
                    similarity_score=score,
                    reason=reason,
                )
            )

        await db.commit()
        return items

    async def recommend_by_query(
        self,
        db: AsyncSession,
        query: str,
        *,
        limit: int = 10,
        open_access_only: bool = False,
    ) -> list[RecommendedPaperItem]:
        db_papers = (await db.execute(select(Paper).limit(50))).scalars().all()
        candidates: list[dict[str, Any]] = [
            {
                "id": p.id,
                "title": p.title,
                "abstract": p.abstract,
                "authors": p.authors_json or [],
                "publication_year": p.publication_year,
                "venue": p.venue,
                "doi": p.doi,
                "citation_count": p.citation_count,
                "is_open_access": p.is_open_access,
                "pdf_url": p.pdf_url,
                "landing_url": p.landing_url,
                "keywords": p.keywords or [],
                "source_providers": p.source_providers or [],
            }
            for p in db_papers
        ]

        try:
            live, _, _ = await self.provider_manager.search(
                PaperSearchQuery(query=query, open_access_only=open_access_only, limit=12),
                requested_providers=["openalex", "arxiv"],
            )
            seen = {c["title"].lower().strip() for c in candidates}
            for np_p in live:
                if np_p.title.lower().strip() not in seen:
                    d = np_p.to_dict()
                    d["id"] = None
                    candidates.append(d)
                    seen.add(np_p.title.lower().strip())
        except Exception as exc:
            logger.warning("recommend_query_live_failed", error=str(exc))

        if open_access_only:
            candidates = [c for c in candidates if c.get("is_open_access") and c.get("pdf_url")]

        scored: list[RecommendedPaperItem] = []
        for cand in candidates:
            cand_text = f"{cand.get('title', '')}. {cand.get('abstract') or ''}".strip()
            sim = round(self._compute_similarity(query, cand_text), 4)
            cat, reason = self._categorize_and_explain(None, cand, sim)
            scored.append(
                RecommendedPaperItem(
                    paper=cand,
                    category=cat,
                    similarity_score=sim,
                    reason=reason,
                )
            )

        scored.sort(key=lambda x: x.similarity_score, reverse=True)
        return scored[:limit]

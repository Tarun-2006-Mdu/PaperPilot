from __future__ import annotations

import asyncio
import math
import re

from app.core.logging import get_logger
from app.database.repositories.paper_repo import normalize_arxiv_id, normalize_doi, normalize_title
from app.providers.arxiv import ArxivProvider
from app.providers.base_provider import BaseAcademicProvider, NormalizedPaper, PaperSearchQuery
from app.providers.crossref import CrossrefProvider
from app.providers.openalex import OpenAlexProvider
from app.providers.semantic_scholar import SemanticScholarProvider

logger = get_logger(__name__)


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower()))


class ProviderManager:
    """
    Coordinates enabled academic search providers, normalizes results,
    deduplicates strictly by DOI -> arXiv ID -> Semantic Scholar ID -> (normalized title + year),
    and computes transparent relevance scores.
    """

    def __init__(
        self,
        providers: dict[str, BaseAcademicProvider] | None = None,
        enabled_providers: dict[str, bool] | None = None,
    ) -> None:
        self.providers: dict[str, BaseAcademicProvider] = providers or {
            "semantic_scholar": SemanticScholarProvider(),
            "openalex": OpenAlexProvider(),
            "arxiv": ArxivProvider(),
            "crossref": CrossrefProvider(),
        }
        self.enabled_providers: dict[str, bool] = enabled_providers or {
            name: True for name in self.providers
        }

    def set_provider_enabled(self, name: str, enabled: bool) -> None:
        if name in self.providers:
            self.enabled_providers[name] = enabled

    def get_enabled_names(self) -> list[str]:
        return [name for name, is_on in self.enabled_providers.items() if is_on and name in self.providers]

    @staticmethod
    def _merge_papers(existing: NormalizedPaper, incoming: NormalizedPaper) -> NormalizedPaper:
        if not existing.abstract and incoming.abstract:
            existing.abstract = incoming.abstract
        if not existing.doi and incoming.doi:
            existing.doi = incoming.doi
        if not existing.arxiv_id and incoming.arxiv_id:
            existing.arxiv_id = incoming.arxiv_id
        if not existing.semantic_scholar_id and incoming.semantic_scholar_id:
            existing.semantic_scholar_id = incoming.semantic_scholar_id
        if not existing.openalex_id and incoming.openalex_id:
            existing.openalex_id = incoming.openalex_id
        if not existing.venue and incoming.venue:
            existing.venue = incoming.venue
        if not existing.publication_year and incoming.publication_year:
            existing.publication_year = incoming.publication_year
        if not existing.publication_date and incoming.publication_date:
            existing.publication_date = incoming.publication_date
        if not existing.pdf_url and incoming.pdf_url:
            existing.pdf_url = incoming.pdf_url
        if not existing.landing_url and incoming.landing_url:
            existing.landing_url = incoming.landing_url
        if not existing.license_info and incoming.license_info:
            existing.license_info = incoming.license_info
        if incoming.is_open_access:
            existing.is_open_access = True
        if (
            incoming.citation_count is not None
            and (existing.citation_count is None or incoming.citation_count > existing.citation_count)
        ):
            existing.citation_count = incoming.citation_count
        if not existing.authors and incoming.authors:
            existing.authors = incoming.authors
        merged_sources = set(existing.source_providers) | set(incoming.source_providers)
        existing.source_providers = sorted(merged_sources)
        merged_kw = list(dict.fromkeys(existing.keywords + incoming.keywords))
        existing.keywords = merged_kw[:12]
        return existing

    @classmethod
    def deduplicate(cls, papers: list[NormalizedPaper]) -> list[NormalizedPaper]:
        """
        Deduplicate strictly in priority order:
        1. DOI
        2. arXiv ID
        3. Semantic Scholar paper ID
        4. Normalized title AND publication year (never title alone)
        """
        deduped: list[NormalizedPaper] = []
        by_doi: dict[str, int] = {}
        by_arxiv: dict[str, int] = {}
        by_s2: dict[str, int] = {}
        by_title_year: dict[tuple[str, int], int] = {}

        for paper in papers:
            paper.doi = normalize_doi(paper.doi)
            paper.arxiv_id = normalize_arxiv_id(paper.arxiv_id)
            norm_title = normalize_title(paper.title)

            match_idx: int | None = None
            if paper.doi and paper.doi in by_doi:
                match_idx = by_doi[paper.doi]
            elif paper.arxiv_id and paper.arxiv_id in by_arxiv:
                match_idx = by_arxiv[paper.arxiv_id]
            elif paper.semantic_scholar_id and paper.semantic_scholar_id in by_s2:
                match_idx = by_s2[paper.semantic_scholar_id]
            elif norm_title and paper.publication_year is not None:
                key = (norm_title, paper.publication_year)
                if key in by_title_year:
                    match_idx = by_title_year[key]

            if match_idx is not None:
                merged = cls._merge_papers(deduped[match_idx], paper)
                deduped[match_idx] = merged
                idx = match_idx
            else:
                idx = len(deduped)
                deduped.append(paper)
                merged = paper

            if merged.doi:
                by_doi[merged.doi] = idx
            if merged.arxiv_id:
                by_arxiv[merged.arxiv_id] = idx
            if merged.semantic_scholar_id:
                by_s2[merged.semantic_scholar_id] = idx
            if norm_title and merged.publication_year is not None:
                by_title_year[(norm_title, merged.publication_year)] = idx

        return deduped

    @staticmethod
    def score_and_rank(
        papers: list[NormalizedPaper],
        query: PaperSearchQuery,
        sort_by: str = "relevance",
    ) -> list[NormalizedPaper]:
        """Compute transparent metadata + lexical/semantic relevance score."""
        query_tokens = _tokenize(query.effective_query())
        for paper in papers:
            title_tokens = _tokenize(paper.title)
            abstract_tokens = _tokenize(paper.abstract or "")

            title_overlap = (
                len(query_tokens & title_tokens) / max(len(query_tokens), 1)
                if query_tokens
                else 0.0
            )
            abstract_overlap = (
                len(query_tokens & abstract_tokens) / max(len(query_tokens), 1)
                if query_tokens
                else 0.0
            )
            author_bonus = 0.0
            if query.author:
                target_author = query.author.lower()
                if any(target_author in (a.get("name", "").lower()) for a in paper.authors):
                    author_bonus = 0.15

            citation_signal = (
                min(math.log1p(max(paper.citation_count, 0)) / 10.0, 0.2)
                if paper.citation_count is not None
                else 0.0
            )
            oa_bonus = 0.05 if paper.is_open_access and paper.pdf_url else 0.0

            score = round(
                min(1.0, (0.50 * title_overlap) + (0.25 * abstract_overlap) + author_bonus + citation_signal + oa_bonus),
                4,
            )
            paper.relevance_score = score
            paper.relevance_explanation = (
                f"title_overlap={title_overlap:.2f}, abstract_overlap={abstract_overlap:.2f}, "
                f"citation_signal={citation_signal:.2f}, oa_bonus={oa_bonus:.2f}"
            )

        if sort_by == "publication_date":
            return sorted(
                papers,
                key=lambda p: (p.publication_year or 0, p.publication_date or "", p.relevance_score),
                reverse=True,
            )
        if sort_by == "citation_count":
            return sorted(
                papers,
                key=lambda p: (p.citation_count if p.citation_count is not None else -1, p.relevance_score),
                reverse=True,
            )
        return sorted(papers, key=lambda p: p.relevance_score, reverse=True)

    async def search(
        self,
        query: PaperSearchQuery,
        *,
        requested_providers: list[str] | None = None,
        sort_by: str = "relevance",
    ) -> tuple[list[NormalizedPaper], list[str], dict[str, str]]:
        """Query enabled providers, deduplicate, score, and return (papers, queried_names, errors)."""
        target_names = requested_providers or self.get_enabled_names()
        active_names = [
            name for name in target_names
            if name in self.providers and self.enabled_providers.get(name, True)
        ]

        if not active_names:
            return [], [], {"providers": "No academic research providers are currently enabled."}

        async def _run_provider(name: str) -> tuple[str, list[NormalizedPaper], str | None]:
            try:
                items = await self.providers[name].search(query)
                return name, items, None
            except Exception as exc:
                logger.warning("provider_search_failed", provider=name, error=str(exc))
                return name, [], str(exc)

        responses = await asyncio.gather(*[_run_provider(name) for name in active_names])

        all_papers: list[NormalizedPaper] = []
        errors: dict[str, str] = {}
        for name, items, err in responses:
            if err:
                errors[name] = err
            else:
                all_papers.extend(items)

        deduped = self.deduplicate(all_papers)
        if query.open_access_only:
            deduped = [p for p in deduped if p.is_open_access]
        if query.venue:
            venue_q = query.venue.lower()
            deduped = [p for p in deduped if p.venue and venue_q in p.venue.lower()]

        ranked = self.score_and_rank(deduped, query, sort_by=sort_by)
        return ranked, active_names, errors

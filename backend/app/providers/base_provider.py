from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PaperSearchQuery:
    """Normalized search parameters across academic providers."""

    query: str
    keywords: list[str] = field(default_factory=list)
    author: str | None = None
    year_from: int | None = None
    year_to: int | None = None
    research_domain: str | None = None
    venue: str | None = None
    publication_type: str | None = None
    open_access_only: bool = False
    limit: int = 15
    offset: int = 0

    def effective_query(self) -> str:
        parts = [self.query.strip()]
        if self.keywords:
            parts.extend(k.strip() for k in self.keywords if k.strip())
        if self.author:
            parts.append(self.author.strip())
        if self.research_domain:
            parts.append(self.research_domain.strip())
        return " ".join(parts).strip()


@dataclass
class NormalizedPaper:
    """Provider-agnostic normalized academic paper metadata."""

    title: str
    abstract: str | None = None
    authors: list[dict[str, Any]] = field(default_factory=list)
    publication_year: int | None = None
    publication_date: str | None = None
    venue: str | None = None
    publication_type: str | None = None
    research_domain: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    semantic_scholar_id: str | None = None
    openalex_id: str | None = None
    citation_count: int | None = None
    reference_count: int | None = None
    is_open_access: bool = False
    pdf_url: str | None = None
    landing_url: str | None = None
    license_info: str | None = None
    source_providers: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    raw_metadata: dict[str, Any] = field(default_factory=dict)
    relevance_score: float = 0.0
    relevance_explanation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "abstract": self.abstract,
            "authors": self.authors,
            "publication_year": self.publication_year,
            "publication_date": self.publication_date,
            "venue": self.venue,
            "publication_type": self.publication_type,
            "research_domain": self.research_domain,
            "doi": self.doi,
            "arxiv_id": self.arxiv_id,
            "semantic_scholar_id": self.semantic_scholar_id,
            "openalex_id": self.openalex_id,
            "citation_count": self.citation_count,
            "reference_count": self.reference_count,
            "is_open_access": self.is_open_access,
            "pdf_url": self.pdf_url,
            "landing_url": self.landing_url,
            "license_info": self.license_info,
            "source_providers": self.source_providers,
            "keywords": self.keywords,
            "raw_metadata": self.raw_metadata,
        }


class BaseAcademicProvider(ABC):
    """Consistent interface implemented by every academic provider adapter."""

    provider_name: str

    @abstractmethod
    async def search(self, query: PaperSearchQuery) -> list[NormalizedPaper]:
        """Search academic papers matching query parameters."""

    async def get_by_doi(self, doi: str) -> NormalizedPaper | None:
        """Optional DOI lookup."""
        return None

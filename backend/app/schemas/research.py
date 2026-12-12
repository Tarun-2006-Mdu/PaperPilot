from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AuthorSchema(BaseModel):
    name: str
    affiliation: str | None = None
    semantic_scholar_id: str | None = None
    openalex_id: str | None = None


class ResearchSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    keywords: list[str] | None = None
    author: str | None = None
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    research_domain: str | None = None
    venue: str | None = None
    publication_type: str | None = None
    open_access_only: bool = False
    providers: list[Literal["semantic_scholar", "openalex", "arxiv", "crossref"]] | None = None
    sort_by: Literal["relevance", "publication_date", "citation_count"] = "relevance"
    page: int = Field(default=1, ge=1, le=50)
    page_size: int = Field(default=15, ge=1, le=50)


class PaperResponse(BaseModel):
    id: str
    title: str
    abstract: str | None = None
    authors: list[AuthorSchema] = Field(default_factory=list)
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
    source_providers: list[str] = Field(default_factory=list)
    relevance_score: float | None = None
    relevance_explanation: str | None = None
    created_at: datetime | None = None


class ResearchSearchResponse(BaseModel):
    research_id: str
    query: str
    total_results: int
    page: int
    page_size: int
    providers_queried: list[str]
    provider_errors: dict[str, str] = Field(default_factory=dict)
    suggested_queries: list[str] = Field(default_factory=list)
    results: list[PaperResponse]


class ResearchHistoryItem(BaseModel):
    id: str
    query: str
    providers_used: list[str]
    total_results: int
    provider_errors: dict[str, str]
    created_at: datetime


class PaperListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[PaperResponse]


class UploadedDocumentResponse(BaseModel):
    id: str
    paper_id: str | None = None
    original_filename: str
    file_size_bytes: int
    sha256_hash: str
    source_type: str
    source_url: str | None = None
    license_info: str | None = None
    page_count: int
    extraction_status: str
    extraction_error: str | None = None
    is_indexed_in_qdrant: bool
    chunk_count: int
    sections: list[dict[str, Any]] = Field(default_factory=list)
    nlp_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class PaperDownloadOutcome(BaseModel):
    paper_id: str
    status: Literal["downloaded", "existing", "unavailable"]
    document: UploadedDocumentResponse | None = None
    message: str
    doi_url: str | None = None
    publisher_url: str | None = None
    alternative_open_access_url: str | None = None
    recommended_accessible_papers: list[dict[str, Any]] = Field(default_factory=list)

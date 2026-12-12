from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AnalyzePaperRequest(BaseModel):
    document_id: str | None = None
    summary_format: Literal["quick", "technical", "research_analysis"] = "research_analysis"
    use_ocr_if_needed: bool = True
    ingest_to_rag: bool = True
    force_refresh: bool = False


class PaperAnalysisResponse(BaseModel):
    summary_id: str
    paper_id: str
    summary_format: str
    llm_provider: str
    llm_model: str
    structured_summary: dict[str, Any]
    nlp_extraction: dict[str, Any]
    citations_used: list[dict[str, Any]] = Field(default_factory=list)
    rendered_markdown: str
    document_completeness: dict[str, Any] | None = None
    created_at: datetime


class ComparisonRequest(BaseModel):
    paper_ids: list[str] = Field(min_length=2, max_length=6)
    title: str | None = None


class ComparisonResponse(BaseModel):
    id: str
    title: str
    paper_ids: list[str]
    comparison_matrix: dict[str, Any]
    narrative_analysis: str
    comparable_metrics: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    narrative_source: str = "llm"
    llm_quota_exceeded: bool = False
    retry_recommended: bool = False
    fallback_notice: str | None = None
    created_at: datetime


class RecommendationSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    paper_id: str | None = None
    limit: int = Field(default=10, ge=1, le=30)
    open_access_only: bool = False


class RecommendedPaperItem(BaseModel):
    paper: dict[str, Any]
    category: str
    similarity_score: float
    reason: str
    score_note: str = "Relevance indicator based on semantic and metadata similarity, not scientific quality."


class RecommendationResponse(BaseModel):
    source_paper_id: str | None = None
    query: str | None = None
    recommendations: list[RecommendedPaperItem]


class ReportGenerateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    report_type: Literal["summary", "comparison", "review"] = "review"
    research_topic: str | None = None
    paper_ids: list[str] = Field(min_length=1, max_length=10)
    comparison_id: str | None = None


class ReportResponse(BaseModel):
    id: str
    title: str
    report_type: str
    research_topic: str | None = None
    paper_ids: list[str]
    file_size_bytes: int
    created_at: datetime

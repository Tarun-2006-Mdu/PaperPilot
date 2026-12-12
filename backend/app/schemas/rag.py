from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RagIngestRequest(BaseModel):
    document_ids: list[str] | None = None
    paper_ids: list[str] | None = None
    chunk_size: int = Field(default=900, ge=250, le=2500)
    chunk_overlap: int = Field(default=150, ge=0, le=500)


class RagIngestResponse(BaseModel):
    ingested_documents: int
    total_chunks: int
    collection_name: str
    details: list[dict[str, Any]]


class RagChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    conversation_id: str | None = None
    paper_ids: list[str] | None = None
    document_ids: list[str] | None = None
    top_k: int = Field(default=6, ge=1, le=20)
    use_hybrid: bool = True


class CitationItem(BaseModel):
    paper_id: str
    paper_title: str
    authors: str
    publication_year: int | None = None
    page_number: int
    section_name: str
    chunk_id: str
    excerpt: str
    score: float
    validated: bool = True


class RagChatResponse(BaseModel):
    conversation_id: str
    message_id: str
    answer: str
    is_grounded: bool
    insufficient_evidence: bool = False
    citations: list[CitationItem] = Field(default_factory=list)
    retrieved_chunks: int = 0
    llm_provider: str
    llm_model: str


class ChatConversationResponse(BaseModel):
    id: str
    title: str
    paper_ids: list[str]
    created_at: datetime
    updated_at: datetime
    messages: list[dict[str, Any]] = Field(default_factory=list)


class WorkflowStartRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    providers: list[str] | None = None
    max_papers: int = Field(default=5, ge=1, le=15)
    auto_approve_report: bool = False


class WorkflowStatusResponse(BaseModel):
    id: str
    workflow_name: str
    status: str
    current_node: str | None = None
    completed_nodes: list[str]
    awaiting_approval: bool
    approved: bool | None = None
    error_message: str | None = None
    state_snapshot: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    completed_at: datetime | None = None


class WorkflowApprovalRequest(BaseModel):
    approved: bool = True
    notes: str | None = None


class ProviderStatusItem(BaseModel):
    name: str
    provider_type: str
    configured: bool
    enabled: bool
    details: dict[str, Any] = Field(default_factory=dict)


class ProviderTestRequest(BaseModel):
    provider_name: str
    toggle_enabled: bool | None = None

from __future__ import annotations

from typing import Any, TypedDict


class ResearchWorkflowState(TypedDict, total=False):
    """Typed state passed across all 17 nodes of the PaperPilot AI LangGraph workflow."""

    workflow_id: str
    user_id: str
    query: str
    providers: list[str]
    max_papers: int
    auto_approve_report: bool
    approved: bool | None

    # Query validation
    query_valid: bool
    validated_query: str
    suggested_queries: list[str]

    # Search, aggregation, deduplication, ranking
    raw_results: list[dict[str, Any]]
    provider_errors: dict[str, str]
    deduplicated_papers: list[dict[str, Any]]
    ranked_papers: list[dict[str, Any]]

    # Open-access & PDF retrieval
    selected_paper: dict[str, Any] | None
    has_accessible_pdf: bool
    pdf_url: str | None
    local_pdf_path: str | None
    document_id: str | None
    paper_id: str | None

    # Extraction, NLP, Chunking, Embedding, Vector storage
    extraction_success: bool
    extracted_text: str
    sections: list[dict[str, Any]]
    nlp_extraction: dict[str, Any]
    chunks: list[dict[str, Any]]
    embeddings: list[list[float]]
    indexed_chunk_count: int

    # Summarization, Recommendations, Citation validation, Report
    summary: dict[str, Any]
    summary_markdown: str
    recommendations: list[dict[str, Any]]
    validated_citations: list[dict[str, Any]]
    citation_warnings: list[str]
    report_id: str | None
    report_title: str | None
    report_content: str | None
    report_path: str | None

    # Progress & Errors
    current_node: str
    completed_nodes: list[str]
    errors: list[str]
    status: str
    final_output: dict[str, Any]

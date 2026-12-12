from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.providers.base_provider import NormalizedPaper, PaperSearchQuery
from app.providers.provider_manager import ProviderManager
from app.providers.unpaywall import UnpaywallProvider
from app.rag.chunking import SemanticChunker
from app.rag.embeddings import EmbeddingService
from app.rag.vector_store import QdrantVectorStore
from app.services.extraction_service import PdfExtractionService
from app.services.pdf_service import PDF_MAGIC_BYTES, validate_pdf_bytes
from app.workflows.agents.research_agents import (
    CitationValidationAgent,
    RecommendationAgent,
    ResearchAnalysisAgent,
    ResearchSearchAgent,
    SummarizationAgent,
)
from app.workflows.states import ResearchWorkflowState

logger = get_logger(__name__)


def _mark_node(state: ResearchWorkflowState, node_name: str) -> list[str]:
    completed = list(state.get("completed_nodes") or [])
    if node_name not in completed:
        completed.append(node_name)
    return completed


async def query_validation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    raw_q = (state.get("query") or "").strip()
    valid = len(raw_q) >= 2
    suggestions = [] if valid else ["transformer retrieval augmented generation", "large language model survey"]
    return {
        "current_node": "query_validation",
        "completed_nodes": _mark_node(state, "query_validation"),
        "query_valid": valid,
        "validated_query": raw_q,
        "suggested_queries": suggestions,
        "errors": list(state.get("errors") or []) + ([] if valid else ["Query must be at least 2 characters."]),
    }


async def research_search_node(state: ResearchWorkflowState) -> dict[str, Any]:
    agent = ResearchSearchAgent()
    query = state.get("validated_query") or state.get("query") or ""
    providers = state.get("providers") or None
    max_papers = int(state.get("max_papers") or 5)

    papers, queried, errors = await agent.run(query, providers=providers, limit=max_papers * 2)
    raw_dicts = [p.to_dict() | {"relevance_score": p.relevance_score} for p in papers]
    return {
        "current_node": "research_search",
        "completed_nodes": _mark_node(state, "research_search"),
        "raw_results": raw_dicts,
        "provider_errors": errors,
    }


async def result_aggregation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    raw = list(state.get("raw_results") or [])
    suggestions: list[str] = list(state.get("suggested_queries") or [])
    if not raw:
        q = state.get("validated_query") or ""
        suggestions.extend([f"{q} survey", f"{q} benchmark"])
    return {
        "current_node": "result_aggregation",
        "completed_nodes": _mark_node(state, "result_aggregation"),
        "suggested_queries": list(dict.fromkeys(suggestions)),
    }


async def deduplication_node(state: ResearchWorkflowState) -> dict[str, Any]:
    raw = state.get("raw_results") or []
    normalized = [
        NormalizedPaper(
            title=item.get("title", ""),
            abstract=item.get("abstract"),
            authors=item.get("authors") or [],
            publication_year=item.get("publication_year"),
            publication_date=item.get("publication_date"),
            venue=item.get("venue"),
            publication_type=item.get("publication_type"),
            research_domain=item.get("research_domain"),
            doi=item.get("doi"),
            arxiv_id=item.get("arxiv_id"),
            semantic_scholar_id=item.get("semantic_scholar_id"),
            openalex_id=item.get("openalex_id"),
            citation_count=item.get("citation_count"),
            reference_count=item.get("reference_count"),
            is_open_access=bool(item.get("is_open_access")),
            pdf_url=item.get("pdf_url"),
            landing_url=item.get("landing_url"),
            license_info=item.get("license_info"),
            source_providers=item.get("source_providers") or [],
            keywords=item.get("keywords") or [],
        )
        for item in raw
        if item.get("title")
    ]
    deduped = ProviderManager.deduplicate(normalized)
    return {
        "current_node": "deduplication",
        "completed_nodes": _mark_node(state, "deduplication"),
        "deduplicated_papers": [p.to_dict() for p in deduped],
    }


async def paper_ranking_node(state: ResearchWorkflowState) -> dict[str, Any]:
    deduped_dicts = state.get("deduplicated_papers") or []
    normalized = [
        NormalizedPaper(
            title=item.get("title", ""),
            abstract=item.get("abstract"),
            authors=item.get("authors") or [],
            publication_year=item.get("publication_year"),
            doi=item.get("doi"),
            arxiv_id=item.get("arxiv_id"),
            semantic_scholar_id=item.get("semantic_scholar_id"),
            openalex_id=item.get("openalex_id"),
            citation_count=item.get("citation_count"),
            is_open_access=bool(item.get("is_open_access")),
            pdf_url=item.get("pdf_url"),
            landing_url=item.get("landing_url"),
            source_providers=item.get("source_providers") or [],
            keywords=item.get("keywords") or [],
        )
        for item in deduped_dicts
    ]
    q = PaperSearchQuery(query=state.get("validated_query") or state.get("query") or "")
    ranked = ProviderManager.score_and_rank(normalized, q, sort_by="relevance")
    max_p = int(state.get("max_papers") or 5)
    ranked_dicts = [p.to_dict() | {"relevance_score": p.relevance_score} for p in ranked[:max_p]]
    selected = ranked_dicts[0] if ranked_dicts else None
    return {
        "current_node": "paper_ranking",
        "completed_nodes": _mark_node(state, "paper_ranking"),
        "ranked_papers": ranked_dicts,
        "selected_paper": selected,
    }


async def open_access_validation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    paper = state.get("selected_paper")
    if not paper:
        return {
            "current_node": "open_access_validation",
            "completed_nodes": _mark_node(state, "open_access_validation"),
            "has_accessible_pdf": False,
            "pdf_url": None,
        }

    pdf_url = paper.get("pdf_url") if paper.get("is_open_access") else None
    if not pdf_url and paper.get("arxiv_id"):
        pdf_url = f"https://arxiv.org/pdf/{paper['arxiv_id']}.pdf"
    if not pdf_url and paper.get("doi"):
        uw = await UnpaywallProvider().lookup_doi(paper["doi"])
        if uw and uw.is_oa and uw.pdf_url:
            pdf_url = uw.pdf_url

    return {
        "current_node": "open_access_validation",
        "completed_nodes": _mark_node(state, "open_access_validation"),
        "has_accessible_pdf": bool(pdf_url),
        "pdf_url": pdf_url,
    }


async def pdf_retrieval_node(state: ResearchWorkflowState) -> dict[str, Any]:
    pdf_url = state.get("pdf_url")
    errors = list(state.get("errors") or [])
    if not pdf_url:
        return {
            "current_node": "pdf_retrieval",
            "completed_nodes": _mark_node(state, "pdf_retrieval"),
            "local_pdf_path": None,
            "has_accessible_pdf": False,
        }

    settings = get_settings()
    settings.ensure_storage_dirs()
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(pdf_url, headers={"User-Agent": "PaperPilotAI/0.1.0"})
        if resp.status_code != 200 or not resp.content.lstrip()[:16].startswith(PDF_MAGIC_BYTES):
            raise ValueError(f"URL did not return valid PDF (status={resp.status_code})")
        validate_pdf_bytes(resp.content, settings.max_upload_size_bytes)
        digest = hashlib.sha256(resp.content).hexdigest()[:16]
        dest = Path(settings.pdf_storage_dir).resolve() / f"wf_{digest}.pdf"
        dest.write_bytes(resp.content)
        return {
            "current_node": "pdf_retrieval",
            "completed_nodes": _mark_node(state, "pdf_retrieval"),
            "local_pdf_path": str(dest),
            "has_accessible_pdf": True,
        }
    except Exception as exc:
        errors.append(f"PDF retrieval failed: {exc}")
        return {
            "current_node": "pdf_retrieval",
            "completed_nodes": _mark_node(state, "pdf_retrieval"),
            "local_pdf_path": None,
            "has_accessible_pdf": False,
            "errors": errors,
        }


async def pdf_extraction_node(state: ResearchWorkflowState) -> dict[str, Any]:
    local_path = state.get("local_pdf_path")
    errors = list(state.get("errors") or [])
    if not local_path:
        return {
            "current_node": "pdf_extraction",
            "completed_nodes": _mark_node(state, "pdf_extraction"),
            "extraction_success": False,
            "extracted_text": "",
            "sections": [],
        }
    try:
        extracted = PdfExtractionService().extract_from_path(local_path)
        return {
            "current_node": "pdf_extraction",
            "completed_nodes": _mark_node(state, "pdf_extraction"),
            "extraction_success": bool(extracted.full_text.strip()),
            "extracted_text": extracted.full_text,
            "sections": [s.to_dict() for s in extracted.sections],
        }
    except Exception as exc:
        errors.append(f"PDF extraction failed (metadata preserved): {exc}")
        return {
            "current_node": "pdf_extraction",
            "completed_nodes": _mark_node(state, "pdf_extraction"),
            "extraction_success": False,
            "extracted_text": "",
            "sections": [],
            "errors": errors,
        }


async def nlp_processing_node(state: ResearchWorkflowState) -> dict[str, Any]:
    text = state.get("extracted_text") or (state.get("selected_paper") or {}).get("abstract") or ""
    sections = state.get("sections") or []
    nlp_data = ResearchAnalysisAgent().run(text, sections)
    return {
        "current_node": "nlp_processing",
        "completed_nodes": _mark_node(state, "nlp_processing"),
        "nlp_extraction": nlp_data,
    }


async def document_chunking_node(state: ResearchWorkflowState) -> dict[str, Any]:
    paper = state.get("selected_paper") or {}
    doc_id = state.get("document_id") or state.get("workflow_id") or "workflow-doc"
    paper_id = state.get("paper_id") or paper.get("doi") or doc_id
    authors = ", ".join(a.get("name", "") for a in (paper.get("authors") or []) if a.get("name")) or "Unknown"

    chunks = SemanticChunker().chunk_document(
        document_id=doc_id,
        paper_id=paper_id,
        paper_title=paper.get("title") or "Untitled",
        authors=authors,
        publication_year=paper.get("publication_year"),
        sections=state.get("sections") or [],
        fallback_text=state.get("extracted_text") or "",
        user_id=state.get("user_id"),
    )
    return {
        "current_node": "document_chunking",
        "completed_nodes": _mark_node(state, "document_chunking"),
        "chunks": [c.to_payload() for c in chunks],
    }


async def embedding_node(state: ResearchWorkflowState) -> dict[str, Any]:
    chunks = state.get("chunks") or []
    errors = list(state.get("errors") or [])
    if not chunks:
        return {
            "current_node": "embedding",
            "completed_nodes": _mark_node(state, "embedding"),
            "embeddings": [],
        }
    try:
        vectors = EmbeddingService().embed_texts([c["text"] for c in chunks])
        return {
            "current_node": "embedding",
            "completed_nodes": _mark_node(state, "embedding"),
            "embeddings": vectors,
        }
    except Exception as exc:
        errors.append(f"Embedding generation failed: {exc}")
        return {
            "current_node": "embedding",
            "completed_nodes": _mark_node(state, "embedding"),
            "embeddings": [],
            "errors": errors,
        }


async def vector_storage_node(state: ResearchWorkflowState) -> dict[str, Any]:
    chunks = state.get("chunks") or []
    embeddings = state.get("embeddings") or []
    errors = list(state.get("errors") or [])
    if not chunks or not embeddings:
        return {
            "current_node": "vector_storage",
            "completed_nodes": _mark_node(state, "vector_storage"),
            "indexed_chunk_count": 0,
        }
    try:
        from app.rag.chunking import DocumentChunk

        chunk_objs = [
            DocumentChunk(
                chunk_id=c["chunk_id"],
                text=c["text"],
                paper_id=c["paper_id"],
                paper_title=c["paper_title"],
                author=c["author"],
                publication_year=c.get("publication_year"),
                document_id=c["document_id"],
                section_name=c["section_name"],
                page_number=c["page_number"],
                user_id=c.get("user_id"),
            )
            for c in chunks
        ]
        count = QdrantVectorStore().upsert_chunks(chunk_objs, embeddings)
        return {
            "current_node": "vector_storage",
            "completed_nodes": _mark_node(state, "vector_storage"),
            "indexed_chunk_count": count,
        }
    except Exception as exc:
        errors.append(f"Qdrant storage skipped/failed: {exc}")
        return {
            "current_node": "vector_storage",
            "completed_nodes": _mark_node(state, "vector_storage"),
            "indexed_chunk_count": 0,
            "errors": errors,
        }


async def research_summarization_node(state: ResearchWorkflowState) -> dict[str, Any]:
    paper = state.get("selected_paper") or {}
    text = state.get("extracted_text") or paper.get("abstract") or ""
    nlp_data = state.get("nlp_extraction") or {}
    errors = list(state.get("errors") or [])
    try:
        summary = await SummarizationAgent().run(paper.get("title", "Selected Paper"), text, nlp_data)
    except Exception as exc:
        errors.append(f"Summarization fallback triggered: {exc}")
        summary = {
            "title": paper.get("title", "Selected Paper"),
            "summary": (
                "Evidence-based summary preserved after LLM error: "
                + (
                    "; ".join(nlp_data.get("research_objectives", [])[:2])
                    or text[:600]
                    or "Not explicitly reported in the available research paper text."
                )
            ),
            "nlp_highlights": nlp_data,
            "llm_used": False,
            "generation_mode": "evidence_fallback",
        }
    return {
        "current_node": "research_summarization",
        "completed_nodes": _mark_node(state, "research_summarization"),
        "summary": summary,
        "summary_markdown": str(summary.get("summary") or ""),
        "errors": errors,
    }


async def recommendation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    selected = state.get("selected_paper")
    candidates = state.get("ranked_papers") or []
    recs = RecommendationAgent.run(selected, candidates, limit=5)
    return {
        "current_node": "recommendation",
        "completed_nodes": _mark_node(state, "recommendation"),
        "recommendations": recs,
    }


async def citation_validation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    summary_text = state.get("summary_markdown") or ""
    chunks = state.get("chunks") or []
    citations, warnings = CitationValidationAgent.run(summary_text, chunks)
    return {
        "current_node": "citation_validation",
        "completed_nodes": _mark_node(state, "citation_validation"),
        "validated_citations": citations,
        "citation_warnings": warnings,
    }


async def report_generation_node(state: ResearchWorkflowState) -> dict[str, Any]:
    approved = state.get("approved")
    auto_approve = bool(state.get("auto_approve_report"))
    if approved is False and not auto_approve:
        return {
            "current_node": "report_generation",
            "completed_nodes": _mark_node(state, "report_generation"),
            "report_path": None,
            "status": "rejected",
        }

    selected = state.get("selected_paper") or {}
    summary = state.get("summary") or {}
    recs = state.get("recommendations") or []
    nlp = state.get("nlp_extraction") or {}
    query = state.get("validated_query") or state.get("query") or "Research Review"

    report_title = f"Research Workflow Report: {selected.get('title') or query}"[:250]
    report_lines = [
        f"# {report_title}",
        f"**Research Topic:** {query}",
        "",
        "## Selected Paper",
        f"- **Title:** {selected.get('title', 'N/A')}",
        f"- **Year:** {selected.get('publication_year', 'N/A')}",
        f"- **DOI:** {selected.get('doi', 'Not reported')}",
        f"- **Abstract:** {selected.get('abstract') or 'Not explicitly reported in the research paper.'}",
        "",
        "## Research Summary & Analysis",
        str(summary.get("summary") or "No summary generated."),
        "",
        "## Extracted NLP Signals",
        f"- **Algorithms:** {', '.join(nlp.get('algorithms', [])) or 'Not reported'}",
        f"- **Datasets:** {', '.join(nlp.get('datasets', [])) or 'Not reported'}",
        f"- **Evaluation Metrics:** {', '.join(nlp.get('evaluation_metrics', [])) or 'Not reported'}",
        "",
        "## Related Recommendations",
    ]
    for r in recs[:5]:
        report_lines.append(f"- {r.get('title')} ({r.get('publication_year', 'n.d.')}) — {r.get('reason')}")

    return {
        "current_node": "report_generation",
        "completed_nodes": _mark_node(state, "report_generation"),
        "report_path": state.get("report_path") or "generated",
        "report_content": "\n".join(report_lines),
        "report_title": report_title,
    }


async def final_response_node(state: ResearchWorkflowState) -> dict[str, Any]:
    completed = _mark_node(state, "final_response")
    final_output = {
        "query": state.get("validated_query") or state.get("query"),
        "total_discovered": len(state.get("ranked_papers") or []),
        "selected_paper": state.get("selected_paper"),
        "has_accessible_pdf": state.get("has_accessible_pdf", False),
        "indexed_chunks": state.get("indexed_chunk_count", 0),
        "summary": state.get("summary") or {},
        "recommendations": state.get("recommendations") or [],
        "validated_citations": state.get("validated_citations") or [],
        "citation_warnings": state.get("citation_warnings") or [],
        "suggested_queries": state.get("suggested_queries") or [],
        "provider_errors": state.get("provider_errors") or {},
        "report_title": state.get("report_title"),
        "report_content": state.get("report_content"),
        "report_id": state.get("report_id"),
        "errors": state.get("errors") or [],
    }
    return {
        "current_node": "final_response",
        "completed_nodes": completed,
        "status": "rejected" if state.get("approved") is False else "completed",
        "final_output": final_output,
    }

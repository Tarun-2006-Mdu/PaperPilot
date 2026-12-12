from __future__ import annotations

from typing import Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.workflows.nodes.pipeline_nodes import (
    citation_validation_node,
    deduplication_node,
    document_chunking_node,
    embedding_node,
    final_response_node,
    nlp_processing_node,
    open_access_validation_node,
    paper_ranking_node,
    pdf_extraction_node,
    pdf_retrieval_node,
    query_validation_node,
    recommendation_node,
    report_generation_node,
    research_search_node,
    research_summarization_node,
    result_aggregation_node,
    vector_storage_node,
)
from app.workflows.states import ResearchWorkflowState

# Shared singleton checkpointer so workflow executions persist across run & approve requests
_GLOBAL_CHECKPOINTER = MemorySaver()


def route_after_query_validation(state: ResearchWorkflowState) -> Literal["research_search", "final_response"]:
    return "research_search" if state.get("query_valid") else "final_response"


def route_after_aggregation(state: ResearchWorkflowState) -> Literal["deduplication", "final_response"]:
    return "deduplication" if state.get("raw_results") else "final_response"


def route_after_open_access(state: ResearchWorkflowState) -> Literal["pdf_retrieval", "nlp_processing"]:
    # Even when no PDF is available, run NLP/summarization on abstract before recommendations
    return "pdf_retrieval" if state.get("has_accessible_pdf") else "nlp_processing"


def route_after_pdf_retrieval(state: ResearchWorkflowState) -> Literal["pdf_extraction", "nlp_processing"]:
    return "pdf_extraction" if state.get("local_pdf_path") else "nlp_processing"


def route_after_extraction(state: ResearchWorkflowState) -> Literal["nlp_processing", "recommendation"]:
    if state.get("extraction_success") or (state.get("selected_paper") or {}).get("abstract"):
        return "nlp_processing"
    return "recommendation"


def route_after_nlp(state: ResearchWorkflowState) -> Literal["document_chunking", "research_summarization"]:
    if state.get("extraction_success") or state.get("extracted_text"):
        return "document_chunking"
    return "research_summarization"


def build_research_graph(
    *,
    interrupt_before_report: bool = False,
    checkpointer: MemorySaver | None = None,
):
    """Build and compile the 17-node PaperPilot AI LangGraph workflow with checkpointing."""
    graph = StateGraph(ResearchWorkflowState)

    graph.add_node("query_validation", query_validation_node)
    graph.add_node("research_search", research_search_node)
    graph.add_node("result_aggregation", result_aggregation_node)
    graph.add_node("deduplication", deduplication_node)
    graph.add_node("paper_ranking", paper_ranking_node)
    graph.add_node("open_access_validation", open_access_validation_node)
    graph.add_node("pdf_retrieval", pdf_retrieval_node)
    graph.add_node("pdf_extraction", pdf_extraction_node)
    graph.add_node("nlp_processing", nlp_processing_node)
    graph.add_node("document_chunking", document_chunking_node)
    graph.add_node("embedding", embedding_node)
    graph.add_node("vector_storage", vector_storage_node)
    graph.add_node("research_summarization", research_summarization_node)
    graph.add_node("recommendation", recommendation_node)
    graph.add_node("citation_validation", citation_validation_node)
    graph.add_node("report_generation", report_generation_node)
    graph.add_node("final_response", final_response_node)

    graph.add_edge(START, "query_validation")
    graph.add_conditional_edges("query_validation", route_after_query_validation)
    graph.add_edge("research_search", "result_aggregation")
    graph.add_conditional_edges("result_aggregation", route_after_aggregation)
    graph.add_edge("deduplication", "paper_ranking")
    graph.add_edge("paper_ranking", "open_access_validation")
    graph.add_conditional_edges("open_access_validation", route_after_open_access)
    graph.add_conditional_edges("pdf_retrieval", route_after_pdf_retrieval)
    graph.add_conditional_edges("pdf_extraction", route_after_extraction)
    graph.add_conditional_edges("nlp_processing", route_after_nlp)
    graph.add_edge("document_chunking", "embedding")
    graph.add_edge("embedding", "vector_storage")
    graph.add_edge("vector_storage", "research_summarization")
    graph.add_edge("research_summarization", "recommendation")
    graph.add_edge("recommendation", "citation_validation")
    graph.add_edge("citation_validation", "report_generation")
    graph.add_edge("report_generation", "final_response")
    graph.add_edge("final_response", END)

    active_checkpointer = checkpointer if checkpointer is not None else _GLOBAL_CHECKPOINTER
    interrupts = ["report_generation"] if interrupt_before_report else None
    return graph.compile(checkpointer=active_checkpointer, interrupt_before=interrupts)

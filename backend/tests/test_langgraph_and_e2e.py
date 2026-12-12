from __future__ import annotations

import httpx
import pytest
import respx
from app.rag.retrieval import HybridRetriever
from app.rag.vector_store import QdrantVectorStore
from app.services.llm_provider import LlmMetadata, LlmProviderManager
from app.workflows.research_graph import build_research_graph
from httpx import AsyncClient
from qdrant_client import QdrantClient
from tests.conftest import make_sample_pdf_bytes
from tests.test_pdf_nlp_and_rag import DeterministicEmbeddingService


@pytest.mark.asyncio
async def test_langgraph_conditional_routing_and_approval_gate():
    graph = build_research_graph(interrupt_before_report=False)

    # 1. Invalid short query routes directly to final_response with suggestions
    invalid_state = await graph.ainvoke(
        {"workflow_id": "wf-bad", "user_id": "u1", "query": "a", "completed_nodes": [], "errors": []},
        config={"configurable": {"thread_id": "wf-bad"}},
    )
    assert invalid_state["query_valid"] is False
    assert "final_response" in invalid_state["completed_nodes"]
    assert "research_search" not in invalid_state["completed_nodes"]

    # 2. Empty search results suggest alternatives and skip PDF/RAG nodes
    with respx.mock:
        respx.get("https://api.openalex.org/works").mock(
            return_value=httpx.Response(200, json={"results": []})
        )
        empty_state = await graph.ainvoke(
            {
                "workflow_id": "wf-empty",
                "user_id": "u1",
                "query": "nonexistent topic xyz123",
                "providers": ["openalex"],
                "completed_nodes": [],
                "errors": [],
            },
            config={"configurable": {"thread_id": "wf-empty"}},
        )
    assert "result_aggregation" in empty_state["completed_nodes"]
    assert "final_response" in empty_state["completed_nodes"]
    assert len(empty_state["suggested_queries"]) >= 1

    # 3. Interrupt before report generation works for human approval
    gated_graph = build_research_graph(interrupt_before_report=True)
    with respx.mock:
        respx.get("https://api.openalex.org/works").mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W999",
                            "display_name": "Accessible Paper",
                            "publication_year": 2024,
                            "abstract_inverted_index": {"Transformer": [0], "retrieval": [1]},
                            "open_access": {"is_oa": False},
                            "authorships": [],
                        }
                    ]
                },
            )
        )
        paused_state = await gated_graph.ainvoke(
            {
                "workflow_id": "wf-gate",
                "user_id": "u1",
                "query": "transformer retrieval",
                "providers": ["openalex"],
                "auto_approve_report": False,
                "completed_nodes": [],
                "errors": [],
            },
            config={"configurable": {"thread_id": "wf-gate"}},
        )
    assert "recommendation" in paused_state["completed_nodes"]
    assert "citation_validation" in paused_state["completed_nodes"]
    assert "report_generation" not in paused_state["completed_nodes"]


@pytest.mark.asyncio
async def test_full_end_to_end_user_workflow(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    # Patch embeddings, Qdrant (in-memory), and LLM generation for deterministic offline E2E verification
    embedder = DeterministicEmbeddingService()
    qdrant_store = QdrantVectorStore(client=QdrantClient(":memory:"), collection_name="e2e_chunks")

    monkeypatch.setattr("app.rag.ingestion.EmbeddingService", lambda *a, **kw: embedder)
    monkeypatch.setattr("app.rag.ingestion.QdrantVectorStore", lambda *a, **kw: qdrant_store)
    monkeypatch.setattr(
        "app.rag.chat_service.HybridRetriever",
        lambda *a, **kw: HybridRetriever(embedding_service=embedder, vector_store=qdrant_store),
    )

    async def fake_llm_generate(self, *, system_prompt: str, user_prompt: str, **kwargs):
        meta = LlmMetadata(provider="groq", model="llama-3.3-70b-versatile", configured=True)
        if "nested structure" in user_prompt:
            return (
                '{"research_analysis": {"research_objective": "Reduce hallucination (Page 1)."}, '
                '"technical_analysis": {"proposed_methodology": "Hybrid RAG (Page 1).", "dataset": "MS MARCO", "algorithms": "Transformer, BM25", "evaluation_metrics": "accuracy, F1"}, '
                '"results": {"key_findings": "88.4% accuracy on MS MARCO (Page 1)."}}',
                meta,
            )
        return "PilotNet achieves 88.4% accuracy on MS MARCO [Page 1].", meta

    monkeypatch.setattr(LlmProviderManager, "generate", fake_llm_generate)
    monkeypatch.setattr(
        LlmProviderManager,
        "get_active_metadata",
        lambda self: LlmMetadata(provider="groq", model="llama-3.3-70b-versatile", configured=True),
    )

    # 1. Register user
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "e2e@example.com", "full_name": "E2E Researcher", "password": "Password123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 2. Search research topic (mock OpenAlex)
    with respx.mock:
        respx.get("https://api.openalex.org/works").mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W1",
                            "display_name": "PilotNet Retrieval Study",
                            "publication_year": 2025,
                            "doi": "https://doi.org/10.1000/pilot1",
                            "cited_by_count": 25,
                            "abstract_inverted_index": {"Retrieval": [0], "augmented": [1], "Transformer": [2]},
                            "open_access": {"is_oa": False},
                            "authorships": [{"author": {"display_name": "Ada Lovelace"}, "institutions": []}],
                        },
                        {
                            "id": "https://openalex.org/W2",
                            "display_name": "Baseline Dense Retrieval",
                            "publication_year": 2024,
                            "doi": "https://doi.org/10.1000/base2",
                            "cited_by_count": 12,
                            "abstract_inverted_index": {"Dense": [0], "retrieval": [1]},
                            "open_access": {"is_oa": False},
                            "authorships": [{"author": {"display_name": "Alan Turing"}, "institutions": []}],
                        },
                    ]
                },
            )
        )
        search_res = await async_client.post(
            "/api/v1/research/search",
            headers=headers,
            json={"query": "retrieval augmented transformer", "providers": ["openalex"]},
        )
    assert search_res.status_code == 200
    papers = search_res.json()["results"]
    assert len(papers) == 2
    paper1_id = papers[0]["id"]
    paper2_id = papers[1]["id"]

    # 3 & 4. View paper metadata
    paper_detail = await async_client.get(f"/api/v1/papers/{paper1_id}", headers=headers)
    assert paper_detail.status_code == 200
    assert paper_detail.json()["doi"] == "10.1000/pilot1"

    # 5. Upload PDF linked to paper1
    pdf_bytes = make_sample_pdf_bytes("PilotNet Retrieval Study")
    upload_res = await async_client.post(
        "/api/v1/papers/upload",
        headers=headers,
        files={"file": ("pilotnet.pdf", pdf_bytes, "application/pdf")},
        data={"paper_id": paper1_id},
    )
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["id"]
    assert upload_res.json()["extraction_status"] == "completed"

    # 6 & 7. Analyze paper & generate summary
    analyze_res = await async_client.post(
        f"/api/v1/analysis/{paper1_id}",
        headers=headers,
        json={"document_id": doc_id, "summary_format": "research_analysis", "ingest_to_rag": True},
    )
    assert analyze_res.status_code == 200
    assert "88.4%" in analyze_res.json()["structured_summary"]["results"]["key_findings"]

    summary_res = await async_client.get(f"/api/v1/analysis/{paper1_id}/summary", headers=headers)
    assert summary_res.status_code == 200

    # 8. Ask question through RAG
    chat_res = await async_client.post(
        "/api/v1/rag/chat",
        headers=headers,
        json={"question": "What accuracy does PilotNet achieve on MS MARCO?", "paper_ids": [paper1_id]},
    )
    assert chat_res.status_code == 200
    assert chat_res.json()["is_grounded"] is True
    assert len(chat_res.json()["citations"]) >= 1

    # 9. Compare two papers
    comp_res = await async_client.post(
        "/api/v1/comparison",
        headers=headers,
        json={"paper_ids": [paper1_id, paper2_id], "title": "PilotNet vs Baseline"},
    )
    assert comp_res.status_code == 201
    assert len(comp_res.json()["comparison_matrix"]["rows"]) == 13

    # 10 & 11. Generate & download PDF report
    rep_res = await async_client.post(
        "/api/v1/reports/generate",
        headers=headers,
        json={
            "title": "RAG Synthesis Report",
            "report_type": "review",
            "research_topic": "Retrieval Augmented Generation",
            "paper_ids": [paper1_id, paper2_id],
            "comparison_id": comp_res.json()["id"],
        },
    )
    assert rep_res.status_code == 201
    report_id = rep_res.json()["id"]

    dl_res = await async_client.get(f"/api/v1/reports/{report_id}/download", headers=headers)
    assert dl_res.status_code == 200
    assert dl_res.content.startswith(b"%PDF-")

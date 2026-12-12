from __future__ import annotations

import httpx
import pytest
import respx
from app.core.exceptions import ExternalProviderError
from app.rag.retrieval import HybridRetriever
from app.rag.vector_store import QdrantVectorStore
from app.services.extraction_service import PdfExtractionService
from app.services.llm_provider import LlmMetadata, LlmProviderManager
from httpx import AsyncClient
from qdrant_client import QdrantClient
from tests.conftest import make_sample_pdf_bytes
from tests.test_pdf_nlp_and_rag import DeterministicEmbeddingService


def test_roman_and_uppercase_heading_extraction_and_metadata(tmp_path):
    pdf_bytes = make_sample_pdf_bytes(
        title="Sparse Attention for Long Contexts",
        body_sections={
            "ABSTRACT": "We propose SparsePilot with 91.2% accuracy on HotpotQA. DOI: 10.1234/sparse.2025",
            "I. INTRODUCTION": "Long-context transformers face quadratic memory bottlenecks.",
            "II. METHODOLOGY": "We apply block-sparse attention with dynamic token pruning.",
            "III. EXPERIMENTAL SETUP": "Evaluated on HotpotQA using 4x A100 GPUs and AdamW.",
            "IV. RESULTS": "SparsePilot achieves 91.2% accuracy and 0.89 F1-score.",
            "V. LIMITATIONS": "Performance degrades on heavily noisy OCR scans.",
            "VI. CONCLUSION": "Future work extends SparsePilot to multilingual retrieval.",
        },
    )
    pdf_path = tmp_path / "roman.pdf"
    pdf_path.write_bytes(pdf_bytes)

    extracted = PdfExtractionService().extract_from_path(pdf_path, use_ocr_if_needed=False)
    sec_names = {s.section_name for s in extracted.sections}
    assert "abstract" in sec_names
    assert "introduction" in sec_names
    assert "methodology" in sec_names
    assert "experiments" in sec_names
    assert "results" in sec_names
    assert "limitations" in sec_names
    assert "conclusion" in sec_names
    assert extracted.pdf_metadata["doi"] == "10.1234/sparse.2025"


@pytest.mark.asyncio
async def test_analysis_error_propagates_instead_of_silent_fallback(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "err@example.com", "full_name": "Err User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pdf_bytes = make_sample_pdf_bytes("Error Handling Paper")
    up = await async_client.post(
        "/api/v1/papers/upload",
        headers=headers,
        files={"file": ("err.pdf", pdf_bytes, "application/pdf")},
    )
    paper_id = up.json()["paper_id"]

    async def broken_llm_json(self, **kwargs):
        raise ExternalProviderError("groq", "Model failed to produce valid JSON", status_code=502)

    monkeypatch.setattr(LlmProviderManager, "generate_json", broken_llm_json)

    res = await async_client.post(
        f"/api/v1/analysis/{paper_id}",
        headers=headers,
        json={"summary_format": "research_analysis", "ingest_to_rag": False},
    )
    assert res.status_code == 502
    assert "groq" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_hierarchical_summarization_and_persistence(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "hier@example.com", "full_name": "Hier User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    long_body = ("We evaluate SparseNet on HotpotQA and achieve 92.5% accuracy. " * 260).strip()
    pdf_bytes = make_sample_pdf_bytes(
        "Long Paper Study",
        body_sections={
            "Abstract": "SparseNet improves retrieval accuracy to 92.5% on HotpotQA.",
            "1. Methodology": long_body,
            "2. Limitations": "Requires precomputed dense indexes.",
        },
    )
    up = await async_client.post(
        "/api/v1/papers/upload",
        headers=headers,
        files={"file": ("long.pdf", pdf_bytes, "application/pdf")},
    )
    paper_id = up.json()["paper_id"]

    condense_calls = []

    async def fake_generate(self, *, system_prompt: str, user_prompt: str, **kwargs):
        condense_calls.append(user_prompt)
        return (
            "Condensed evidence: SparseNet achieves 92.5% accuracy on HotpotQA [Page 1].",
            LlmMetadata(provider="groq", model="openai/gpt-oss-120b", configured=True),
        )

    async def fake_generate_json(self, *, system_prompt: str, user_prompt: str, **kwargs):
        return (
            {
                "research_analysis": {
                    "research_problem": "Quadratic attention scaling in long documents (Page 1).",
                    "research_objective": "Improve multi-hop QA accuracy (Page 1).",
                    "existing_limitations": "High memory cost.",
                    "proposed_solution": "SparseNet block-sparse attention (Page 1).",
                },
                "technical_analysis": {
                    "proposed_methodology": "Hierarchical sparse attention.",
                    "algorithms": "SparseNet",
                    "model_architecture": "Encoder-decoder Transformer",
                    "dataset": "HotpotQA",
                    "experimental_setup": "4x A100 GPUs",
                    "evaluation_metrics": "Accuracy",
                },
                "results": {
                    "key_findings": "92.5% accuracy on HotpotQA (Page 1).",
                    "performance_results": "92.5% accuracy.",
                    "comparison_with_previous_research": "Outperforms dense baselines.",
                    "important_numerical_observations": "92.5% accuracy.",
                },
                "critical_analysis": {
                    "research_strengths": "Strong accuracy-efficiency tradeoff.",
                    "research_limitations": "Requires precomputed dense indexes.",
                    "potential_biases": "English-only benchmark.",
                    "missing_experimental_evidence": "Not explicitly reported in the research paper.",
                },
                "research_opportunities": {
                    "identified_research_gaps": "Multilingual transfer.",
                    "future_research_directions": "Extend to cross-lingual retrieval.",
                    "possible_improvements": "Dynamic index updates.",
                },
                "final_conclusion": {
                    "overall_contribution": "Efficient sparse retrieval Transformer.",
                    "practical_applications": "Enterprise scientific QA.",
                    "important_takeaways": "Sparse attention preserves 92.5% accuracy.",
                },
                "evidence_statuses": {"dataset": "Explicitly stated"},
            },
            LlmMetadata(provider="groq", model="openai/gpt-oss-120b", configured=True),
        )

    monkeypatch.setattr(LlmProviderManager, "generate", fake_generate)
    monkeypatch.setattr(LlmProviderManager, "generate_json", fake_generate_json)

    res = await async_client.post(
        f"/api/v1/analysis/{paper_id}",
        headers=headers,
        json={"summary_format": "research_analysis", "ingest_to_rag": False},
    )
    assert res.status_code == 200
    assert len(condense_calls) >= 2  # Hierarchical chunking invoked on >14k char text
    assert res.json()["structured_summary"]["technical_analysis"]["dataset"] == "HotpotQA"

    # Persistence check via GET /analysis/{paper_id}
    fetched = await async_client.get(f"/api/v1/analysis/{paper_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["summary_id"] == res.json()["summary_id"]


@pytest.mark.asyncio
async def test_rag_document_id_filtering_and_delete_cleanup(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    embedder = DeterministicEmbeddingService()
    qdrant_store = QdrantVectorStore(client=QdrantClient(":memory:"), collection_name="rag_filter_test")

    monkeypatch.setattr("app.rag.ingestion.EmbeddingService", lambda *a, **kw: embedder)
    monkeypatch.setattr("app.rag.ingestion.QdrantVectorStore", lambda *a, **kw: qdrant_store)
    monkeypatch.setattr("app.api.v1.papers.QdrantVectorStore", lambda *a, **kw: qdrant_store)
    monkeypatch.setattr(
        "app.rag.chat_service.HybridRetriever",
        lambda *a, **kw: HybridRetriever(embedding_service=embedder, vector_store=qdrant_store),
    )

    async def fake_llm(self, **kwargs):
        return (
            "PilotNet uses PyMuPDF and Qdrant [Page 1].",
            LlmMetadata(provider="groq", model="openai/gpt-oss-120b", configured=True),
        )

    monkeypatch.setattr(LlmProviderManager, "generate", fake_llm)
    monkeypatch.setattr(
        LlmProviderManager,
        "get_active_metadata",
        lambda self: LlmMetadata(provider="groq", model="openai/gpt-oss-120b", configured=True),
    )

    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "rag@example.com", "full_name": "Rag User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    up = await async_client.post(
        "/api/v1/papers/upload",
        headers=headers,
        files={"file": ("pilot.pdf", make_sample_pdf_bytes("PilotNet"), "application/pdf")},
    )
    doc_id = up.json()["id"]

    ing = await async_client.post(
        "/api/v1/rag/ingest",
        headers=headers,
        json={"document_ids": [doc_id]},
    )
    assert ing.status_code == 200
    assert ing.json()["total_chunks"] >= 1

    # Query explicitly by document_ids
    chat = await async_client.post(
        "/api/v1/rag/chat",
        headers=headers,
        json={"question": "Explain the proposed methodology.", "document_ids": [doc_id]},
    )
    assert chat.status_code == 200
    assert chat.json()["retrieved_chunks"] >= 1
    assert chat.json()["is_grounded"] is True

    # Delete document removes Qdrant points too
    del_res = await async_client.delete(f"/api/v1/papers/documents/{doc_id}", headers=headers)
    assert del_res.status_code == 204
    assert qdrant_store.count_points(document_ids=[doc_id]) == 0


@pytest.mark.asyncio
async def test_langgraph_approval_resumes_and_persists_report(async_client: AsyncClient):
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "wf@example.com", "full_name": "WF User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    with respx.mock:
        respx.get("https://api.openalex.org/works").mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W777",
                            "display_name": "Quantum Circuit Optimization",
                            "publication_year": 2024,
                            "doi": "https://doi.org/10.1000/qco2024",
                            "abstract_inverted_index": {"Quantum": [0], "circuit": [1], "optimization": [2]},
                            "open_access": {"is_oa": False},
                            "authorships": [{"author": {"display_name": "Ada Lovelace"}, "institutions": []}],
                        }
                    ]
                },
            )
        )
        run_res = await async_client.post(
            "/api/v1/workflows/run",
            headers=headers,
            json={"query": "quantum circuit optimization", "providers": ["openalex"], "auto_approve_report": False},
        )
    assert run_res.status_code == 201
    wf_data = run_res.json()
    assert wf_data["status"] == "awaiting_approval"
    assert wf_data["awaiting_approval"] is True
    wf_id = wf_data["id"]

    # Approve and resume workflow
    app_res = await async_client.post(
        f"/api/v1/workflows/{wf_id}/approve",
        headers=headers,
        json={"approved": True},
    )
    assert app_res.status_code == 200
    approved_wf = app_res.json()
    assert approved_wf["status"] == "completed"
    assert approved_wf["awaiting_approval"] is False
    assert "report_generation" in approved_wf["completed_nodes"]
    assert "final_response" in approved_wf["completed_nodes"]
    report_id = approved_wf["state_snapshot"]["report_id"]
    assert report_id

    # Verify generated PDF report is downloadable
    dl = await async_client.get(f"/api/v1/reports/{report_id}/download", headers=headers)
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-")

    # Idempotent repeat approval must not create duplicate reports
    app_res2 = await async_client.post(
        f"/api/v1/workflows/{wf_id}/approve",
        headers=headers,
        json={"approved": True},
    )
    assert app_res2.json()["state_snapshot"]["report_id"] == report_id

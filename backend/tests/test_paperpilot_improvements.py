from __future__ import annotations

import fitz
import pytest
from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.database.database import get_session_factory
from app.database.models import Paper
from app.services.comparison_service import (
    QUOTA_FALLBACK_NOTICE,
    generate_fallback_comparison_narrative,
)
from app.services.extraction_service import (
    PARTIAL_EXTRACTION_WARNING,
    PdfExtractionService,
    _parse_authors_from_front_matter,
    reconstruct_broken_sentences,
    strip_repeating_headers_footers,
)
from app.services.llm_provider import (
    LlmProviderManager,
    classify_llm_exception,
    deduplicate_context_lines,
    estimate_tokens,
)
from app.services.nlp_service import NlpService
from app.services.summarization_service import classify_paper_type
from app.workflows.nodes.pipeline_nodes import research_summarization_node
from httpx import AsyncClient
from sqlalchemy import select
from tests.conftest import make_sample_pdf_bytes


def test_complete_and_partial_and_ocr_pdf_extraction(tmp_path):
    # Complete multi-page paper with all key academic sections
    complete_bytes = make_sample_pdf_bytes(
        title="Multi-Author Retrieval Architectures",
        body_sections={
            "Abstract": "We present PilotNet for multi-hop scientific retrieval across benchmarks.",
            "1. Introduction": "Scientific literature synthesis requires faithful page-level citations.",
            "2. Methodology": "We integrate PyMuPDF section parsing with Qdrant hybrid retrieval.",
            "3. Results": "On HotpotQA, PilotNet achieves 89.2% F1-score over baseline BM25.",
            "4. Conclusion": "Future research will expand cross-lingual benchmark coverage.",
            "References": "[1] Vaswani et al., Attention Is All You Need, NeurIPS 2017.",
        },
    )
    comp_path = tmp_path / "complete.pdf"
    comp_path.write_bytes(complete_bytes)
    comp_extracted = PdfExtractionService().extract_from_path(comp_path, use_ocr_if_needed=False)
    assert comp_extracted.completeness["status"] == "Complete extraction"
    assert comp_extracted.completeness["is_complete"] is True
    assert comp_extracted.completeness["warning"] is None

    # Partial paper (single snippet lacking conclusion & references)
    partial_doc = fitz.open()
    page = partial_doc.new_page()
    page.insert_text((72, 72), "Excerpt Only\nAlice Smith, Bob Jones\nAbstract: Brief partial note without ending.")
    part_path = tmp_path / "partial.pdf"
    partial_doc.save(part_path)
    partial_doc.close()

    part_extracted = PdfExtractionService().extract_from_path(part_path, use_ocr_if_needed=False)
    assert part_extracted.completeness["status"] == "Partial extraction"
    assert part_extracted.completeness["warning"] == PARTIAL_EXTRACTION_WARNING

    # Blank / scanned PDF requiring OCR
    blank_doc = fitz.open()
    blank_doc.new_page()
    blank_path = tmp_path / "scanned.pdf"
    blank_doc.save(blank_path)
    blank_doc.close()

    ocr_extracted = PdfExtractionService().extract_from_path(blank_path, use_ocr_if_needed=False)
    assert ocr_extracted.completeness["status"] == "OCR required"
    assert ocr_extracted.completeness["ocr_required_pages"] == [1]


def test_header_footer_stripping_sentence_reconstruction_and_multi_author():
    pages = [
        {"page_number": 1, "text": "Journal of AI Systems Vol. 12\nFirst line hyphen-\nated word continues here.\nPage 1"},
        {"page_number": 2, "text": "Journal of AI Systems Vol. 12\nSecond page carries experimental findings.\nPage 2"},
        {"page_number": 3, "text": "Journal of AI Systems Vol. 12\nThird page summarizes conclusions.\nPage 3"},
    ]
    cleaned = strip_repeating_headers_footers(pages)
    assert "Journal of AI Systems" not in cleaned[0]["text"]
    assert "Page 1" not in cleaned[0]["text"]
    assert reconstruct_broken_sentences("analy-\nsis shows high accu-\nracy") == "analysis shows high accuracy"

    authors = _parse_authors_from_front_matter(
        "\n".join(
            [
                "Deep Retrieval for Scientific Corpora",
                "Alice Johnson, Bob Lee, and Carol Martinez",
                "Department of Computer Science",
                "Abstract: In this work we study...",
            ]
        ),
        "Deep Retrieval for Scientific Corpora",
    )
    names = [a["name"] for a in authors]
    assert names == ["Alice Johnson", "Bob Lee", "Carol Martinez"]


def test_nlp_strict_dataset_algorithm_and_numerical_filtering():
    text = (
        "[Page 1] We use PyTorch, LangGraph, and Transformer architectures with AdamW optimization. "
        "Note that training datasets and smaller datasets or different datasets from arXiv were discussed, "
        "while empirical evaluation was conducted exclusively on HotpotQA and ImageNet datasets. "
        "For example, suppose an illustrative accuracy of 50% occurs in a toy case. "
        "[Page 4] In 2024, our Transformer achieved 92.4% accuracy and 0.91 F1-score on HotpotQA."
    )
    extracted = NlpService().extract_information(text, [{"section_name": "results", "page_start": 4, "page_end": 4, "text": text}])

    lower_datasets = {d.lower() for d in extracted["datasets"]}
    assert "hotpotqa" in lower_datasets
    assert "imagenet" in lower_datasets
    for forbidden in ("training", "smaller", "different", "arxiv"):
        assert forbidden not in lower_datasets

    assert "AdamW" in extracted["technical_information"]["algorithms"]
    assert "Transformer" in extracted["technical_information"]["model_architectures"]
    assert "PyTorch" in extracted["technical_information"]["frameworks"]

    num_results = extracted["numerical_results"]
    assert any("92.4%" in r for r in num_results)
    assert not any("toy case" in r.lower() for r in num_results)


def test_paper_type_classification():
    conceptual_type = classify_paper_type(
        "This paper explains fundamental concepts of machine learning and deep learning and analytical model-building differences.",
        title="An Overview of Machine Learning and Deep Learning Concepts",
    )
    assert conceptual_type == "conceptual_paper"

    exp_type = classify_paper_type(
        "We train ResNet-50 on ImageNet with AdamW hyperparameters and run ablation baseline experiments.",
        title="Residual Representation Benchmarks",
        sections=[{"section_name": "experiments"}, {"section_name": "results"}],
    )
    assert exp_type == "experimental_research"


def test_groq_429_classification_and_retry_behavior():
    # Daily token quota exhaustion (TPD) must be detected cleanly and NOT retried repeatedly
    daily_err = classify_llm_exception(
        Exception(
            "Error code: 429 - {'error': {'message': 'Rate limit reached for model openai/gpt-oss-120b on tokens per day (TPD): Limit 100000, Used 99900, Please try again in 14m22s', 'code': 'rate_limit_exceeded'}}"
        ),
        "groq",
        "openai/gpt-oss-120b",
    )
    assert daily_err.is_daily_quota is True
    assert daily_err.error_type == "tpd_exhausted"
    assert daily_err.retryable is False
    assert daily_err.retry_after_seconds is not None and daily_err.retry_after_seconds > 800

    # Transient 503 error should classify as retryable upstream_server_error
    transient_err = classify_llm_exception(
        Exception("HTTP 503 Service Unavailable"),
        "groq",
        "openai/gpt-oss-120b",
    )
    assert transient_err.is_daily_quota is False
    assert transient_err.retryable is True
    assert transient_err.error_type == "upstream_server_error"

    # Context deduplication & token estimation sanity check
    long_repeated = "Line A repeated across pages " + ("x" * 90)
    deduped = deduplicate_context_lines(f"{long_repeated}\nLine B unique\n{long_repeated}")
    assert deduped.count(long_repeated) == 1
    assert estimate_tokens("hello world " * 10) > 10


@pytest.mark.asyncio
async def test_groq_retry_skips_daily_quota_and_uses_fallback_model(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "gsk-test-secret-never-logged")
    monkeypatch.setattr(settings, "groq_model", "primary-model")
    monkeypatch.setattr(settings, "groq_fallback_model", "fallback-model")

    mgr = LlmProviderManager()
    called_models: list[str] = []

    class FakeChatResponse:
        def __init__(self, content: str) -> None:
            self.content = content

    class FakeChatClient:
        def __init__(self, model_name: str) -> None:
            self.model_name = model_name

        async def ainvoke(self, _messages):
            called_models.append(self.model_name)
            if self.model_name == "primary-model":
                raise Exception(
                    "Error code: 429 - Rate limit reached on tokens per day (TPD), please try again in 10m"
                )
            return FakeChatResponse("Fallback response content")

    def fake_create_chat_model(*, temperature: float = 0.1, max_tokens: int = 2048, model_override: str | None = None):
        return FakeChatClient(model_override or settings.groq_model)

    monkeypatch.setattr(mgr, "create_chat_model", fake_create_chat_model)

    reply, meta = await mgr.generate(
        system_prompt="Summarize",
        user_prompt="Paper text",
        max_retries=2,
    )
    assert reply == "Fallback response content"
    assert meta.model == "fallback-model"
    # Primary model called strictly ONCE (not retried on TPD exhaustion!), then fallback called once
    assert called_models == ["primary-model", "fallback-model"]


@pytest.mark.asyncio
async def test_comparison_preserves_matrix_and_generates_fallback_narrative_on_quota(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "gsk-test-quota")

    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "cmpq@example.com", "full_name": "Compare Quota", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pdf1 = make_sample_pdf_bytes("Study One: BM25 Retrieval", body_sections={"Abstract": "Study One uses BM25 on HotpotQA achieving 81.2% accuracy."})
    pdf2 = make_sample_pdf_bytes("Study Two: Dense RAG", body_sections={"Abstract": "Study Two uses Transformer dense retrieval on MS MARCO achieving 88.0% F1-score."})

    up1 = await async_client.post("/api/v1/papers/upload", headers=headers, files={"file": ("p1.pdf", pdf1, "application/pdf")})
    up2 = await async_client.post("/api/v1/papers/upload", headers=headers, files={"file": ("p2.pdf", pdf2, "application/pdf")})
    p1_id = up1.json()["paper_id"]
    p2_id = up2.json()["paper_id"]

    async def quota_boom(self, **_kwargs):
        raise ExternalProviderError(
            "groq",
            "Groq daily token limit exceeded",
            status_code=429,
            error_type="daily_quota_exceeded",
            is_daily_quota=True,
        )

    monkeypatch.setattr(LlmProviderManager, "generate_json", quota_boom)
    monkeypatch.setattr(LlmProviderManager, "generate", quota_boom)

    res = await async_client.post("/api/v1/comparison", headers=headers, json={"paper_ids": [p1_id, p2_id]})
    assert res.status_code == 201
    body = res.json()
    assert len(body["comparison_matrix"]["rows"]) == 13
    assert body["narrative_source"] == "evidence_fallback"
    assert body["llm_quota_exceeded"] is True
    assert body["fallback_notice"] == QUOTA_FALLBACK_NOTICE
    assert "Evidence-Based Comparative Synthesis" in body["narrative_analysis"]

    # Retry succeeds once Groq recovers
    async def recovered_llm(self, **_kwargs):
        return "## AI Restored Synthesis\n\nDetailed methodological comparison.", mgr_meta()

    from app.services.llm_provider import LlmMetadata

    def mgr_meta():
        return LlmMetadata("groq", "openai/gpt-oss-120b", True)

    monkeypatch.setattr(LlmProviderManager, "generate", recovered_llm)
    retry_res = await async_client.post(f"/api/v1/comparison/{body['id']}/retry-narrative", headers=headers)
    assert retry_res.status_code == 200
    assert retry_res.json()["narrative_source"] == "llm"
    assert retry_res.json()["fallback_notice"] is None


def test_deterministic_fallback_narrative_missing_dimensions():
    prose = generate_fallback_comparison_narrative(
        [
            {"paper_id": "1", "title": "Paper A", "year": 2024, "datasets": "Not explicitly reported in the available research paper text."},
            {"paper_id": "2", "title": "Paper B", "year": 2025, "datasets": "Not explicitly reported in the available research paper text."},
        ],
        warnings=[],
    )
    assert "does not explicitly report datasets" in prose
    assert "Overall Comparative Conclusion" in prose


@pytest.mark.asyncio
async def test_report_pdf_generation_with_sections_and_workflow_fallback(
    async_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    reg = await async_client.post(
        "/api/v1/auth/register",
        json={"email": "rep@example.com", "full_name": "Report User", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pdf_bytes = make_sample_pdf_bytes("Structured Evidence Paper")
    up = await async_client.post("/api/v1/papers/upload", headers=headers, files={"file": ("rep.pdf", pdf_bytes, "application/pdf")})
    paper_id = up.json()["paper_id"]

    # Update Paper metadata with multiple authors + DOI to confirm ReportLab preservation
    session_factory = get_session_factory()
    async with session_factory() as db:
        paper = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one()
        paper.authors_json = [{"name": "Alice Smith"}, {"name": "Bob Jones"}, {"name": "Carol Lee"}]
        paper.publication_year = 2025
        paper.doi = "10.1234/report.2025"
        paper.venue = "NeurIPS"
        await db.commit()

    rep_res = await async_client.post(
        "/api/v1/reports/generate",
        headers=headers,
        json={"title": "Comprehensive Pilot Report", "report_type": "review", "paper_ids": [paper_id]},
    )
    assert rep_res.status_code == 201
    rep_id = rep_res.json()["id"]

    dl = await async_client.get(f"/api/v1/reports/{rep_id}/download", headers=headers)
    assert dl.status_code == 200
    assert dl.content[:4] == b"%PDF"

    # Extract rendered report PDF text with PyMuPDF to confirm multiple authors, sections 1-7, and DOI
    doc = fitz.open(stream=dl.content, filetype="pdf")
    full_pdf_text = "\n".join(page.get_text("text") for page in doc)
    doc.close()
    assert "Alice Smith, Bob Jones, Carol Lee" in full_pdf_text
    assert "Section 1: Abstract" in full_pdf_text
    assert "Section 3: Technical Analysis" in full_pdf_text
    assert "Section 7: References" in full_pdf_text
    assert "10.1234/report.2025" in full_pdf_text

    # Verify LangGraph summarization node preserves results gracefully when LLM raises
    async def broken_agent_run(self, *_args, **_kwargs):
        raise RuntimeError("Simulated LLM outage")

    from app.workflows.agents.research_agents import SummarizationAgent

    monkeypatch.setattr(SummarizationAgent, "run", broken_agent_run)
    node_out = await research_summarization_node(
        {
            "selected_paper": {"title": "Structured Evidence Paper", "abstract": "Valid abstract"},
            "extracted_text": "Valid abstract",
            "nlp_extraction": {"research_objectives": ["Reduce hallucinations."]},
            "completed_nodes": [],
            "errors": [],
        }  # type: ignore[arg-type]
    )
    assert node_out["summary"]["generation_mode"] == "evidence_fallback"
    assert "Reduce hallucinations." in node_out["summary_markdown"]

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.exceptions import DocumentValidationError
from app.rag.chunking import SemanticChunker
from app.rag.citation_validator import CitationValidator
from app.rag.retrieval import HybridRetriever
from app.rag.vector_store import QdrantVectorStore
from app.services.extraction_service import PdfExtractionService
from app.services.nlp_service import NlpService
from app.services.pdf_service import validate_pdf_bytes
from qdrant_client import QdrantClient
from tests.conftest import make_sample_pdf_bytes


class DeterministicEmbeddingService:
    """Fast deterministic embedding mock for isolated unit & Qdrant integration tests."""

    dimension = 8
    model_name = "deterministic-test"

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for txt in texts:
            low = txt.lower()
            vec = [
                1.0 if "pilotnet" in low or "transformer" in low else 0.1,
                1.0 if "ms marco" in low or "dataset" in low else 0.1,
                1.0 if "pymupdf" in low or "methodology" in low else 0.1,
                1.0 if "limitation" in low or "ocr" in low else 0.1,
                1.0 if "accuracy" in low or "88.4%" in low else 0.1,
                0.2,
                0.2,
                0.2,
            ]
            vectors.append(vec)
        return vectors

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]


def test_pdf_validation_extraction_and_nlp(tmp_path: Path):
    with pytest.raises(DocumentValidationError):
        validate_pdf_bytes(b"not a real pdf", max_bytes=1024 * 1024)

    pdf_bytes = make_sample_pdf_bytes()
    assert validate_pdf_bytes(pdf_bytes, max_bytes=5 * 1024 * 1024) >= 1

    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(pdf_bytes)

    extracted = PdfExtractionService().extract_from_path(pdf_path, use_ocr_if_needed=False)
    assert extracted.page_count >= 1
    assert "PilotNet" in extracted.full_text
    assert any(sec.section_name == "methodology" for sec in extracted.sections)

    nlp_data = NlpService().extract_information(
        extracted.full_text,
        [s.to_dict() for s in extracted.sections],
    )
    assert "Transformer" in nlp_data["algorithms"]
    assert "MS MARCO" in nlp_data["datasets"]
    assert len(nlp_data["evaluation_metrics"]) >= 1
    assert len(nlp_data["numerical_results"]) >= 1


def test_semantic_chunking_qdrant_retrieval_and_citation_validation(tmp_path: Path):
    pdf_path = tmp_path / "rag_sample.pdf"
    pdf_path.write_bytes(make_sample_pdf_bytes())
    extracted = PdfExtractionService().extract_from_path(pdf_path, use_ocr_if_needed=False)

    chunker = SemanticChunker(chunk_size=300, chunk_overlap=40)
    chunks = chunker.chunk_document(
        document_id="doc-1",
        paper_id="paper-1",
        paper_title="PilotNet Paper",
        authors="Ada Lovelace",
        publication_year=2025,
        sections=[s.to_dict() for s in extracted.sections],
        fallback_text=extracted.full_text,
        user_id="user-1",
    )
    assert len(chunks) >= 2
    assert all(c.paper_id == "paper-1" and c.page_number >= 1 for c in chunks)

    embedder = DeterministicEmbeddingService()
    store = QdrantVectorStore(client=QdrantClient(":memory:"), collection_name="test_chunks")
    vectors = embedder.embed_texts([c.text for c in chunks])
    upserted = store.upsert_chunks(chunks, vectors)
    assert upserted == len(chunks)

    retriever = HybridRetriever(embedding_service=embedder, vector_store=store)
    hits = retriever.retrieve(
        "Which dataset and accuracy does PilotNet achieve?",
        top_k=4,
        paper_ids=["paper-1"],
        user_id="user-1",
    )
    assert len(hits) >= 1

    # Valid citation check
    ans, cits, grounded = CitationValidator.validate_answer_against_chunks(
        "PilotNet achieves 88.4% accuracy on MS MARCO (Page 1).",
        hits,
    )
    assert grounded is True
    assert len(cits) >= 1
    assert "Citation Validator Note" not in ans

    # Unverified page number must be flagged
    flagged_ans, _, is_grounded_bad = CitationValidator.validate_answer_against_chunks(
        "Reported on Page 99.",
        hits,
    )
    assert is_grounded_bad is False
    assert "could not be verified" in flagged_ans

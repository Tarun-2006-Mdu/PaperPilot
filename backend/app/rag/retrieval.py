from __future__ import annotations

import re
from typing import Any

from app.rag.embeddings import EmbeddingService
from app.rag.vector_store import QdrantVectorStore

SECTION_HINTS: dict[str, tuple[str, ...]] = {
    "abstract": ("abstract", "overview", "summary"),
    "introduction": ("introduction", "objective", "motivation", "goal", "problem"),
    "methodology": ("methodology", "method", "approach", "architecture", "algorithm", "proposed"),
    "proposed_approach": ("methodology", "method", "approach", "architecture", "algorithm", "proposed"),
    "dataset": ("dataset", "datasets", "data", "benchmark", "corpus"),
    "experiments": ("experiment", "experimental", "setup", "evaluation"),
    "results": ("result", "results", "finding", "findings", "performance", "accuracy", "score"),
    "limitations": ("limitation", "limitations", "drawback", "weakness"),
    "conclusion": ("conclusion", "conclusions", "future", "takeaway"),
}


def _lexical_overlap_score(query: str, text: str) -> float:
    q_tokens = set(re.findall(r"[a-z0-9]{2,}", query.lower()))
    t_tokens = set(re.findall(r"[a-z0-9]{2,}", text.lower()))
    if not q_tokens or not t_tokens:
        return 0.0
    return len(q_tokens & t_tokens) / len(q_tokens)


def _section_intent_boost(query: str, section_name: str) -> float:
    q_low = query.lower()
    cues = SECTION_HINTS.get(section_name.lower(), ())
    if cues and any(c in q_low for c in cues):
        return 0.12
    return 0.0


class HybridRetriever:
    """
    Hybrid retrieval over Qdrant dense embeddings + lexical term-overlap + section-intent reranking.
    Supports single-paper, multi-paper, and document-ID metadata filtering.
    """

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        vector_store: QdrantVectorStore | None = None,
    ) -> None:
        self.embedding_service = embedding_service or EmbeddingService()
        self.vector_store = vector_store or QdrantVectorStore()

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 6,
        paper_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        user_id: str | None = None,
        section_name: str | None = None,
        use_hybrid: bool = True,
    ) -> list[dict[str, Any]]:
        query_vector = self.embedding_service.embed_query(query)
        candidate_k = min(max(top_k * 4, 16), 50) if use_hybrid else top_k

        candidates = self.vector_store.search(
            query_vector=query_vector,
            top_k=candidate_k,
            paper_ids=paper_ids,
            document_ids=document_ids,
            user_id=user_id,
            section_name=section_name,
        )

        if not candidates:
            return []

        if use_hybrid:
            for item in candidates:
                dense_score = float(item.get("score") or 0.0)
                lex_score = _lexical_overlap_score(query, item.get("text") or "")
                sec_boost = _section_intent_boost(query, str(item.get("section_name") or ""))
                item["dense_score"] = dense_score
                item["lexical_score"] = lex_score
                item["score"] = round(min(1.0, (0.68 * dense_score) + (0.22 * lex_score) + sec_boost), 4)

            candidates.sort(key=lambda x: x["score"], reverse=True)

        return candidates[:top_k]

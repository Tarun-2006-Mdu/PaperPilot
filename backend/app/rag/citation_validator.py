from __future__ import annotations

import re
from typing import Any


class CitationValidator:
    """
    Validates generated answers and citations strictly against retrieved source chunks.
    Prevents fabricated citations and marks ungrounded claims.
    """

    @staticmethod
    def build_verified_citations(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        citations: list[dict[str, Any]] = []
        seen_chunk_ids: set[str] = set()
        for ch in chunks:
            cid = str(ch.get("chunk_id") or "")
            if cid in seen_chunk_ids:
                continue
            seen_chunk_ids.add(cid)
            text = str(ch.get("text") or "").strip()
            excerpt = text[:320] + ("..." if len(text) > 320 else "")
            citations.append(
                {
                    "paper_id": str(ch.get("paper_id") or ""),
                    "paper_title": str(ch.get("paper_title") or ch.get("filename") or "Unknown Paper"),
                    "authors": str(ch.get("author") or "Unknown Author"),
                    "publication_year": ch.get("publication_year"),
                    "page_number": int(ch.get("page_number") or 1),
                    "section_name": str(ch.get("section_name") or "body"),
                    "chunk_id": cid,
                    "excerpt": excerpt,
                    "score": float(ch.get("score") or 0.0),
                    "validated": True,
                }
            )
        return citations

    @staticmethod
    def validate_answer_against_chunks(
        answer: str,
        chunks: list[dict[str, Any]],
        *,
        min_relevance_score: float = 0.05,
    ) -> tuple[str, list[dict[str, Any]], bool]:
        """
        Verify whether the retrieved chunks contain sufficient evidence and whether
        cited page numbers exist in retrieved chunks.
        Returns (validated_answer, validated_citations, is_grounded).
        """
        if not chunks:
            return (
                "The available documents do not contain sufficient information to answer this question reliably.",
                [],
                False,
            )

        best_score = max(float(c.get("score") or 0.0) for c in chunks)
        if best_score < min_relevance_score:
            return (
                "The retrieved passages have very low relevance to your question, so the available "
                "documents do not support a reliable grounded answer.",
                CitationValidator.build_verified_citations(chunks[:2]),
                False,
            )

        valid_pages = {int(c.get("page_number") or 1) for c in chunks}
        cited_pages = {int(m) for m in re.findall(r"Page\s+(\d+)", answer, flags=re.IGNORECASE)}
        unverified_pages = cited_pages - valid_pages

        cleaned_answer = answer
        if unverified_pages:
            cleaned_answer += (
                f"\n\n[Citation Validator Note: Page reference(s) {sorted(unverified_pages)} "
                f"were not present in the retrieved chunks and could not be verified. "
                f"Verified source pages: {sorted(valid_pages)}.]"
            )

        verified_citations = CitationValidator.build_verified_citations(chunks)
        return cleaned_answer, verified_citations, len(unverified_pages) == 0

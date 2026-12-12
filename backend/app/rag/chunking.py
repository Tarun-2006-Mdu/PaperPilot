from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_text_splitters import RecursiveCharacterTextSplitter


@dataclass
class DocumentChunk:
    """Semantic chunk with full provenance metadata for citation grounding."""

    chunk_id: str
    text: str
    paper_id: str
    paper_title: str
    author: str
    publication_year: int | None
    document_id: str
    section_name: str
    page_number: int
    user_id: str | None = None
    chunk_index: int = 0
    filename: str | None = None
    source: str | None = None
    embedding_model: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "paper_id": self.paper_id,
            "paper_title": self.paper_title,
            "author": self.author,
            "publication_year": self.publication_year,
            "document_id": self.document_id,
            "filename": self.filename or self.paper_title,
            "section_name": self.section_name,
            "page_number": self.page_number,
            "source": self.source or "upload",
            "user_id": self.user_id,
            "embedding_model": self.embedding_model,
        }


def _infer_page_number(chunk_text: str, default_page: int) -> int:
    matches = re.findall(r"\[Page (\d+)\]", chunk_text)
    if matches:
        return int(matches[0])
    return default_page


class SemanticChunker:
    """Splits extracted PDF sections into overlapping semantic chunks preserving page & section metadata."""

    def __init__(self, chunk_size: int = 900, chunk_overlap: int = 150) -> None:
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ". ", "; ", " ", ""],
        )

    def chunk_document(
        self,
        *,
        document_id: str,
        paper_id: str,
        paper_title: str,
        authors: str,
        publication_year: int | None,
        sections: list[dict[str, Any]],
        fallback_text: str = "",
        user_id: str | None = None,
        filename: str | None = None,
        source: str | None = None,
        embedding_model: str | None = None,
    ) -> list[DocumentChunk]:
        chunks: list[DocumentChunk] = []

        target_sections = sections
        if not target_sections and fallback_text.strip():
            target_sections = [
                {
                    "section_name": "body",
                    "page_start": 1,
                    "page_end": 1,
                    "text": fallback_text,
                }
            ]

        global_idx = 0
        for sec in target_sections:
            sec_name = str(sec.get("section_name") or "body")
            sec_text = str(sec.get("text") or "").strip()
            if not sec_text:
                continue
            page_start = int(sec.get("page_start") or 1)
            splits = self.splitter.split_text(sec_text)
            for idx, piece in enumerate(splits):
                clean_piece = piece.strip()
                if len(clean_piece) < 20:
                    continue
                page_num = _infer_page_number(clean_piece, page_start)
                chunk_uuid = str(
                    uuid.uuid5(uuid.NAMESPACE_DNS, f"{document_id}:{sec_name}:{idx}:{global_idx}:{clean_piece[:40]}")
                )
                chunks.append(
                    DocumentChunk(
                        chunk_id=chunk_uuid,
                        text=clean_piece,
                        paper_id=paper_id,
                        paper_title=paper_title,
                        author=authors,
                        publication_year=publication_year,
                        document_id=document_id,
                        section_name=sec_name,
                        page_number=page_num,
                        user_id=user_id,
                        chunk_index=global_idx,
                        filename=filename,
                        source=source,
                        embedding_model=embedding_model,
                    )
                )
                global_idx += 1

        return chunks

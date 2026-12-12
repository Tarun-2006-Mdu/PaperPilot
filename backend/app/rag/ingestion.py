from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.database.models import Paper, UploadedDocument
from app.rag.chunking import SemanticChunker
from app.rag.embeddings import EmbeddingService
from app.rag.vector_store import QdrantVectorStore

logger = get_logger(__name__)


class RagIngestionService:
    """Chunks extracted PDF documents, generates embeddings, and indexes them in Qdrant."""

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        vector_store: QdrantVectorStore | None = None,
    ) -> None:
        self.embedding_service = embedding_service or EmbeddingService()
        self.vector_store = vector_store or QdrantVectorStore()

    async def ingest_document(
        self,
        db: AsyncSession,
        document: UploadedDocument,
        *,
        chunk_size: int = 900,
        chunk_overlap: int = 150,
    ) -> dict[str, Any]:
        paper: Paper | None = None
        if document.paper_id:
            paper = (
                await db.execute(select(Paper).where(Paper.id == document.paper_id))
            ).scalar_one_or_none()

        paper_title = paper.title if paper else document.original_filename
        authors = (
            ", ".join(a.get("name", "") for a in (paper.authors_json or []) if a.get("name"))
            if paper
            else "Unknown Author"
        ) or "Unknown Author"
        pub_year = paper.publication_year if paper else None

        chunker = SemanticChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        chunks = chunker.chunk_document(
            document_id=document.id,
            paper_id=paper.id if paper else document.id,
            paper_title=paper_title,
            authors=authors,
            publication_year=pub_year,
            sections=document.sections_json or [],
            fallback_text=document.extracted_text or "",
            user_id=document.user_id,
            filename=document.original_filename,
            source=document.source_type,
            embedding_model=getattr(self.embedding_service, "model_name", "unknown"),
        )

        if not chunks:
            return {
                "document_id": document.id,
                "chunks_indexed": 0,
                "status": "skipped_empty",
            }

        texts = [c.text for c in chunks]
        vectors = self.embedding_service.embed_texts(texts)

        # Remove stale chunks for this document before re-indexing
        self.vector_store.delete_by_document(document.id)
        indexed = self.vector_store.upsert_chunks(chunks, vectors)

        document.is_indexed_in_qdrant = True
        document.chunk_count = indexed
        await db.commit()
        await db.refresh(document)

        logger.info(
            "rag_document_ingested",
            document_id=document.id,
            paper_id=paper.id if paper else document.id,
            user_id=document.user_id,
            chunks=indexed,
            embedding_model=getattr(self.embedding_service, "model_name", "unknown"),
        )
        return {
            "document_id": document.id,
            "paper_id": paper.id if paper else document.id,
            "chunks_indexed": indexed,
            "status": "indexed",
        }

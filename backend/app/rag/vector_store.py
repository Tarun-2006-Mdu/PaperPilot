from __future__ import annotations

from typing import Any

from qdrant_client import QdrantClient, models

from app.core.config import get_settings
from app.core.exceptions import PaperPilotError
from app.core.logging import get_logger
from app.rag.chunking import DocumentChunk

logger = get_logger(__name__)


class QdrantVectorStore:
    """Qdrant vector database wrapper with metadata filtering, dimension safety, and health checking."""

    def __init__(
        self,
        *,
        url: str | None = None,
        api_key: str | None = None,
        collection_name: str | None = None,
        client: QdrantClient | None = None,
    ) -> None:
        settings = get_settings()
        self.url = url or settings.qdrant_url
        self.api_key = (api_key if api_key is not None else settings.qdrant_api_key) or None
        self.collection_name = collection_name or settings.qdrant_collection
        self._client = client

    def get_client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=self.url, api_key=self.api_key, timeout=15)
        return self._client

    def ensure_collection(self, vector_size: int) -> None:
        client = self.get_client()
        existing = [c.name for c in client.get_collections().collections]
        if self.collection_name not in existing:
            client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )
            for field_name in ("paper_id", "document_id", "user_id", "section_name"):
                client.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            logger.info("qdrant_collection_created", collection=self.collection_name, size=vector_size)
        else:
            info = client.get_collection(self.collection_name)
            vectors_cfg = info.config.params.vectors
            existing_size = getattr(vectors_cfg, "size", None)
            if existing_size and int(existing_size) != vector_size:
                raise PaperPilotError(
                    f"Qdrant collection '{self.collection_name}' expects dimension {existing_size}, "
                    f"but embedding model produced {vector_size}. Re-create collection or re-index documents.",
                    status_code=409,
                )

    def upsert_chunks(self, chunks: list[DocumentChunk], vectors: list[list[float]]) -> int:
        if not chunks or not vectors:
            return 0
        self.ensure_collection(len(vectors[0]))
        points = [
            models.PointStruct(
                id=chunk.chunk_id,
                vector=vec,
                payload=chunk.to_payload(),
            )
            for chunk, vec in zip(chunks, vectors, strict=True)
        ]
        self.get_client().upsert(collection_name=self.collection_name, points=points, wait=True)
        logger.info("qdrant_chunks_upserted", count=len(points), collection=self.collection_name)
        return len(points)

    def delete_by_document(self, document_id: str) -> None:
        client = self.get_client()
        existing = [c.name for c in client.get_collections().collections]
        if self.collection_name not in existing:
            return
        client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
        )

    def count_points(
        self,
        *,
        user_id: str | None = None,
        paper_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
    ) -> int:
        client = self.get_client()
        existing = [c.name for c in client.get_collections().collections]
        if self.collection_name not in existing:
            return 0
        query_filter = self._build_filter(
            paper_ids=paper_ids,
            document_ids=document_ids,
            user_id=user_id,
            section_name=None,
        )
        res = client.count(collection_name=self.collection_name, count_filter=query_filter, exact=True)
        return int(res.count)

    @staticmethod
    def _build_filter(
        *,
        paper_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        user_id: str | None = None,
        section_name: str | None = None,
    ) -> models.Filter | None:
        must_conditions: list[models.Condition] = []
        if paper_ids and document_ids:
            must_conditions.append(
                models.Filter(
                    should=[
                        models.FieldCondition(key="paper_id", match=models.MatchAny(any=paper_ids)),
                        models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids)),
                    ]
                )
            )
        elif paper_ids:
            # Support matching either paper_id or document_id when callers pass paper/doc IDs
            must_conditions.append(
                models.Filter(
                    should=[
                        models.FieldCondition(key="paper_id", match=models.MatchAny(any=paper_ids)),
                        models.FieldCondition(key="document_id", match=models.MatchAny(any=paper_ids)),
                    ]
                )
            )
        elif document_ids:
            must_conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=document_ids),
                )
            )

        if user_id:
            must_conditions.append(
                models.FieldCondition(
                    key="user_id",
                    match=models.MatchValue(value=user_id),
                )
            )
        if section_name:
            must_conditions.append(
                models.FieldCondition(
                    key="section_name",
                    match=models.MatchValue(value=section_name),
                )
            )
        return models.Filter(must=must_conditions) if must_conditions else None

    def search(
        self,
        *,
        query_vector: list[float],
        top_k: int = 8,
        paper_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        user_id: str | None = None,
        section_name: str | None = None,
    ) -> list[dict[str, Any]]:
        client = self.get_client()
        existing = [c.name for c in client.get_collections().collections]
        if self.collection_name not in existing:
            return []

        query_filter = self._build_filter(
            paper_ids=paper_ids,
            document_ids=document_ids,
            user_id=user_id,
            section_name=section_name,
        )
        hits = client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        ).points

        results: list[dict[str, Any]] = []
        for hit in hits:
            payload = dict(hit.payload or {})
            payload["score"] = float(hit.score)
            results.append(payload)
        return results

    def check_health(self) -> tuple[bool, str]:
        try:
            collections = self.get_client().get_collections()
            return True, f"connected ({len(collections.collections)} collections)"
        except Exception as exc:
            return False, str(exc)

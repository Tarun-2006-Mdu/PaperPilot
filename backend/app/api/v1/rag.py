from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.database.database import get_db
from app.database.models import ChatConversation, ChatMessage, UploadedDocument, User
from app.rag.chat_service import RagChatService
from app.rag.ingestion import RagIngestionService
from app.schemas.rag import (
    ChatConversationResponse,
    RagChatRequest,
    RagChatResponse,
    RagIngestRequest,
    RagIngestResponse,
)

router = APIRouter(prefix="/rag", tags=["RAG Research Chat"])


@router.post("/ingest", response_model=RagIngestResponse)
async def ingest_documents_to_rag(
    payload: RagIngestRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RagIngestResponse:
    stmt = select(UploadedDocument).where(UploadedDocument.user_id == current_user.id)
    if payload.document_ids:
        stmt = stmt.where(UploadedDocument.id.in_(payload.document_ids))
    elif payload.paper_ids:
        stmt = stmt.where(UploadedDocument.paper_id.in_(payload.paper_ids))

    docs = (await db.execute(stmt)).scalars().all()
    if not docs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No matching user documents found for RAG ingestion.",
        )

    service = RagIngestionService()
    details = []
    total_chunks = 0
    for doc in docs:
        res = await service.ingest_document(
            db,
            doc,
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
        )
        details.append(res)
        total_chunks += int(res.get("chunks_indexed", 0))

    settings = get_settings()
    return RagIngestResponse(
        ingested_documents=len(details),
        total_chunks=total_chunks,
        collection_name=settings.qdrant_collection,
        details=details,
    )


@router.post("/chat", response_model=RagChatResponse)
async def rag_chat(
    payload: RagChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RagChatResponse:
    service = RagChatService()
    try:
        return await service.answer_question(db, current_user, payload)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)


@router.get("/conversations", response_model=list[ChatConversationResponse])
async def list_conversations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChatConversationResponse]:
    convs = (
        await db.execute(
            select(ChatConversation)
            .where(ChatConversation.user_id == current_user.id)
            .order_by(ChatConversation.updated_at.desc())
            .limit(25)
        )
    ).scalars().all()

    items: list[ChatConversationResponse] = []
    for conv in convs:
        msgs = (
            await db.execute(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conv.id)
                .order_by(ChatMessage.created_at.asc())
            )
        ).scalars().all()
        items.append(
            ChatConversationResponse(
                id=conv.id,
                title=conv.title,
                paper_ids=conv.paper_ids or [],
                created_at=conv.created_at,
                updated_at=conv.updated_at,
                messages=[
                    {
                        "id": m.id,
                        "role": m.role,
                        "content": m.content,
                        "citations": m.citations,
                        "is_grounded": m.is_grounded,
                        "created_at": m.created_at.isoformat(),
                    }
                    for m in msgs
                ],
            )
        )
    return items

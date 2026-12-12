from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1.papers import enrich_paper_from_pdf_metadata
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.core.logging import get_logger
from app.database.database import get_db
from app.database.models import Paper, PaperSummary, UploadedDocument, User
from app.rag.ingestion import RagIngestionService
from app.schemas.analysis import AnalyzePaperRequest, PaperAnalysisResponse
from app.services.extraction_service import PdfExtractionService
from app.services.nlp_service import NlpService
from app.services.pdf_service import PdfService
from app.services.summarization_service import SummarizationService

router = APIRouter(prefix="/analysis", tags=["AI Research Analysis"])
logger = get_logger(__name__)


@router.post("/{paper_id}", response_model=PaperAnalysisResponse)
async def analyze_paper(
    paper_id: str,
    payload: AnalyzePaperRequest = AnalyzePaperRequest(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaperAnalysisResponse:
    started = time.monotonic()
    paper = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one_or_none()
    if paper is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Paper not found.")

    logger.info(
        "analysis_started",
        paper_id=paper_id,
        user_id=current_user.id,
        summary_format=payload.summary_format,
    )

    doc: UploadedDocument | None = None
    if payload.document_id:
        doc = (
            await db.execute(
                select(UploadedDocument).where(
                    UploadedDocument.id == payload.document_id,
                    UploadedDocument.user_id == current_user.id,
                )
            )
        ).scalar_one_or_none()
    if doc is None:
        doc = (
            await db.execute(
                select(UploadedDocument)
                .where(
                    UploadedDocument.paper_id == paper.id,
                    UploadedDocument.user_id == current_user.id,
                )
                .order_by(UploadedDocument.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    # Attempt authorized open-access PDF download if no document is stored yet
    if doc is None and (paper.is_open_access or paper.arxiv_id or paper.doi):
        outcome = await PdfService().download_authorized_paper_pdf(db, current_user, paper.id)
        if outcome.document is not None:
            doc = (
                await db.execute(
                    select(UploadedDocument).where(UploadedDocument.id == outcome.document.id)
                )
            ).scalar_one_or_none()

    # Extract text & NLP if document exists and hasn't been extracted yet
    nlp_data: dict = {}
    completeness: dict | None = None
    if doc is not None:
        if doc.extraction_status != "completed" or not doc.extracted_text:
            try:
                extracted = PdfExtractionService().extract_from_path(
                    doc.file_path, use_ocr_if_needed=payload.use_ocr_if_needed
                )
                sections_dicts = [s.to_dict() for s in extracted.sections]
                nlp_data = NlpService().extract_information(extracted.full_text, sections_dicts)
                completeness = extracted.completeness
                doc.extracted_text = extracted.full_text
                doc.sections_json = sections_dicts
                doc.nlp_metadata = {
                    **nlp_data,
                    "document_completeness": completeness,
                    "pdf_metadata": {k: v for k, v in extracted.pdf_metadata.items() if k != "abstract"},
                }
                doc.extraction_status = (
                    "failed"
                    if completeness.get("status") in ("Extraction failed", "extraction_failed")
                    else "completed"
                )
                await enrich_paper_from_pdf_metadata(db, paper.id, extracted.pdf_metadata)
                await db.commit()
                await db.refresh(doc)
                await db.refresh(paper)
            except Exception as exc:
                doc.extraction_status = "failed"
                doc.extraction_error = str(exc)
                await db.commit()
                logger.error("analysis_pdf_extraction_failed", paper_id=paper_id, document_id=doc.id, error=str(exc))
        else:
            existing_meta = dict(doc.nlp_metadata or {})
            completeness = existing_meta.get("document_completeness")
            nlp_data = NlpService().extract_information(
                doc.extracted_text or "", doc.sections_json or []
            )
            if not completeness:
                from app.services.extraction_service import (
                    ExtractedSection,
                    assess_document_completeness,
                )

                raw_secs = list(doc.sections_json or [])
                typed_secs = [
                    ExtractedSection(
                        section_name=str(s.get("section_name") or "body"),
                        page_start=int(s.get("page_start") or 1),
                        page_end=int(s.get("page_end") or 1),
                        text=str(s.get("text") or ""),
                    )
                    for s in raw_secs
                    if isinstance(s, dict)
                ]
                pages_payload = [
                    {"page_number": i + 1, "text": str(s.get("text") or "")}
                    for i, s in enumerate(raw_secs)
                    if isinstance(s, dict)
                ] or [{"page_number": 1, "text": doc.extracted_text or ""}]
                completeness = assess_document_completeness(
                    page_count=max(1, doc.page_count or len(pages_payload)),
                    pages=pages_payload,
                    sections=typed_secs,
                    ocr_required_pages=[],
                    used_ocr=False,
                )
            doc.nlp_metadata = {
                **existing_meta,
                **nlp_data,
                "document_completeness": completeness,
            }

        if payload.ingest_to_rag and doc.extraction_status == "completed" and not doc.is_indexed_in_qdrant:
            try:
                await RagIngestionService().ingest_document(db, doc)
            except Exception as exc:
                logger.warning("analysis_rag_ingest_failed", paper_id=paper_id, document_id=doc.id, error=str(exc))
    elif paper.abstract:
        nlp_data = NlpService().extract_information(paper.abstract, [])

    # Reuse an already valid summary for this paper & format unless force_refresh is requested
    if not payload.force_refresh:
        existing_summary = (
            await db.execute(
                select(PaperSummary)
                .where(
                    PaperSummary.paper_id == paper.id,
                    PaperSummary.summary_format == payload.summary_format,
                )
                .order_by(PaperSummary.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if (
            existing_summary is not None
            and isinstance(existing_summary.structured_summary, dict)
            and existing_summary.structured_summary.get("research_analysis")
            and (doc is None or existing_summary.created_at >= doc.updated_at)
        ):
            logger.info(
                "analysis_reused_cached_summary",
                summary_id=existing_summary.id,
                paper_id=paper.id,
                summary_format=payload.summary_format,
            )
            return PaperAnalysisResponse(
                summary_id=existing_summary.id,
                paper_id=paper.id,
                summary_format=existing_summary.summary_format,
                llm_provider=existing_summary.llm_provider,
                llm_model=existing_summary.llm_model,
                structured_summary=existing_summary.structured_summary,
                nlp_extraction=existing_summary.nlp_extraction or nlp_data,
                citations_used=existing_summary.citations_used or [],
                rendered_markdown=existing_summary.rendered_markdown,
                document_completeness=(existing_summary.structured_summary or {}).get("document_completeness") or completeness,
                created_at=existing_summary.created_at,
            )

    try:
        structured, citations, markdown, provider, model = await SummarizationService().generate_summary(
            paper=paper,
            document=doc,
            nlp_extraction=nlp_data,
            summary_format=payload.summary_format,
        )
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)

    summary = PaperSummary(
        paper_id=paper.id,
        user_id=current_user.id,
        summary_format=payload.summary_format,
        llm_provider=provider,
        llm_model=model,
        structured_summary=structured,
        nlp_extraction=nlp_data,
        citations_used=citations,
        rendered_markdown=markdown,
    )
    db.add(summary)
    await db.commit()
    await db.refresh(summary)

    logger.info(
        "analysis_completed",
        summary_id=summary.id,
        paper_id=paper.id,
        document_id=doc.id if doc else None,
        llm_provider=provider,
        llm_model=model,
        duration_ms=round((time.monotonic() - started) * 1000, 2),
    )

    return PaperAnalysisResponse(
        summary_id=summary.id,
        paper_id=paper.id,
        summary_format=summary.summary_format,
        llm_provider=summary.llm_provider,
        llm_model=summary.llm_model,
        structured_summary=summary.structured_summary,
        nlp_extraction=summary.nlp_extraction,
        citations_used=summary.citations_used,
        rendered_markdown=summary.rendered_markdown,
        document_completeness=(summary.structured_summary or {}).get("document_completeness") or completeness,
        created_at=summary.created_at,
    )


@router.get("/{paper_id}", response_model=PaperAnalysisResponse)
async def get_latest_analysis(
    paper_id: str,
    format: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaperAnalysisResponse:
    stmt = select(PaperSummary).where(PaperSummary.paper_id == paper_id)
    if format:
        stmt = stmt.where(PaperSummary.summary_format == format)
    summary = (
        await db.execute(stmt.order_by(PaperSummary.created_at.desc()).limit(1))
    ).scalar_one_or_none()
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No analysis found for this paper yet. Run POST /analysis/{paper_id} first.",
        )
    return PaperAnalysisResponse(
        summary_id=summary.id,
        paper_id=summary.paper_id,
        summary_format=summary.summary_format,
        llm_provider=summary.llm_provider,
        llm_model=summary.llm_model,
        structured_summary=summary.structured_summary,
        nlp_extraction=summary.nlp_extraction,
        citations_used=summary.citations_used,
        rendered_markdown=summary.rendered_markdown,
        document_completeness=(summary.structured_summary or {}).get("document_completeness"),
        created_at=summary.created_at,
    )


@router.get("/{paper_id}/summary")
async def get_paper_summary_markdown(
    paper_id: str,
    format: str = "research_analysis",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    summary = (
        await db.execute(
            select(PaperSummary)
            .where(PaperSummary.paper_id == paper_id, PaperSummary.summary_format == format)
            .order_by(PaperSummary.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if summary is None:
        summary = (
            await db.execute(
                select(PaperSummary)
                .where(PaperSummary.paper_id == paper_id)
                .order_by(PaperSummary.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if summary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found.")
    return {
        "summary_id": summary.id,
        "paper_id": summary.paper_id,
        "summary_format": summary.summary_format,
        "rendered_markdown": summary.rendered_markdown,
        "structured_summary": summary.structured_summary,
    }

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import PaperPilotError, raise_http_from_app_error
from app.core.logging import get_logger
from app.database.database import get_db
from app.database.models import Paper, UploadedDocument, User
from app.database.repositories.paper_repo import PaperRepository, normalize_doi, normalize_title
from app.rag.vector_store import QdrantVectorStore
from app.schemas.research import (
    PaperDownloadOutcome,
    PaperListResponse,
    PaperResponse,
    UploadedDocumentResponse,
)
from app.services.extraction_service import PdfExtractionService
from app.services.nlp_service import NlpService
from app.services.pdf_service import PdfService, document_to_response
from app.services.search_service import paper_orm_to_response

router = APIRouter(prefix="/papers", tags=["Papers & Documents"])
logger = get_logger(__name__)


async def _cross_check_external_metadata(paper: Paper, provenance: dict[str, str]) -> None:
    """Fill still-missing bibliographic fields via Crossref or OpenAlex without overwriting PDF values."""
    doi = normalize_doi(paper.doi)
    if not doi:
        return

    from app.providers.crossref import CrossrefProvider
    from app.providers.openalex import OpenAlexProvider

    providers: list[tuple[str, Any]] = [
        ("crossref", CrossrefProvider()),
        ("openalex", OpenAlexProvider()),
    ]
    for source_name, provider in providers:
        if paper.authors_json and paper.publication_year and paper.venue and paper.abstract:
            break
        try:
            rec = await asyncio.wait_for(provider.get_by_doi(doi), timeout=4.0)
        except Exception as exc:
            logger.debug("metadata_crosscheck_skipped", provider=source_name, doi=doi, error=str(exc))
            continue
        if not rec:
            continue
        if not paper.authors_json and rec.authors:
            paper.authors_json = [{"name": a.name, "affiliation": a.affiliation} for a in rec.authors if a.name]
            provenance["authors"] = source_name
        if paper.publication_year is None and rec.publication_year:
            paper.publication_year = rec.publication_year
            provenance["publication_year"] = source_name
        if not paper.venue and rec.venue:
            paper.venue = rec.venue[:300]
            provenance["venue"] = source_name
        if not paper.abstract and rec.abstract:
            paper.abstract = rec.abstract
            provenance["abstract"] = source_name
        if not paper.keywords and rec.keywords:
            paper.keywords = rec.keywords[:15]
            provenance["keywords"] = source_name


async def enrich_paper_from_pdf_metadata(
    db: AsyncSession,
    paper_id: str | None,
    pdf_meta: dict[str, Any],
) -> None:
    """Populate missing Paper metadata from extracted PDF front matter and track provenance."""
    if not paper_id or not pdf_meta:
        return
    paper = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one_or_none()
    if paper is None:
        return

    raw_meta: dict[str, Any] = dict(paper.raw_metadata or {})
    provenance: dict[str, str] = dict(raw_meta.get("metadata_provenance") or {})

    pdf_authors = pdf_meta.get("authors") or []
    if pdf_authors and (
        not paper.authors_json
        or (len(pdf_authors) > len(paper.authors_json) and "user_upload" in (paper.source_providers or []))
    ):
        paper.authors_json = pdf_authors
        provenance["authors"] = "pdf"

    if paper.publication_year is None and pdf_meta.get("publication_year"):
        paper.publication_year = pdf_meta["publication_year"]
        provenance["publication_year"] = "pdf"

    if not paper.abstract and pdf_meta.get("abstract"):
        paper.abstract = pdf_meta["abstract"]
        provenance["abstract"] = "pdf"

    if not paper.keywords and pdf_meta.get("keywords"):
        paper.keywords = pdf_meta["keywords"]
        provenance["keywords"] = "pdf"

    if not paper.venue and pdf_meta.get("venue"):
        paper.venue = str(pdf_meta["venue"])[:300]
        provenance["venue"] = "pdf"

    if not paper.doi and pdf_meta.get("doi"):
        cand_doi = normalize_doi(pdf_meta["doi"])
        if cand_doi:
            dup = (
                await db.execute(select(Paper.id).where(Paper.doi == cand_doi, Paper.id != paper.id))
            ).scalar_one_or_none()
            if dup is None:
                paper.doi = cand_doi
                provenance["doi"] = "pdf"

    # Replace generic filename-like titles if PDF front matter extracted a cleaner title
    title_looks_generic = (
        len(paper.title) < 35
        or "_" in paper.title
        or paper.title.lower().endswith(".pdf")
    )
    if (
        pdf_meta.get("title")
        and "user_upload" in (paper.source_providers or [])
        and title_looks_generic
        and len(str(pdf_meta["title"])) >= 8
    ):
        paper.title = str(pdf_meta["title"])[:500]
        paper.normalized_title = normalize_title(paper.title)
        provenance["title"] = "pdf"

    for extra_key in ("volume", "issue", "page_range", "references", "references_count", "figure_captions"):
        if pdf_meta.get(extra_key):
            raw_meta[extra_key] = pdf_meta[extra_key]

    with contextlib.suppress(Exception):
        await _cross_check_external_metadata(paper, provenance)

    raw_meta["metadata_provenance"] = provenance
    paper.raw_metadata = raw_meta


@router.get("", response_model=PaperListResponse)
async def list_papers(
    q: str | None = Query(default=None),
    year: int | None = Query(default=None),
    open_access_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaperListResponse:
    repo = PaperRepository(db)
    items, total = await repo.list_papers(
        query=q,
        year=year,
        open_access_only=open_access_only,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaperListResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[paper_orm_to_response(p) for p in items],
    )


@router.get("/documents/mine", response_model=list[UploadedDocumentResponse])
async def list_my_documents(
    q: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[UploadedDocumentResponse]:
    stmt = select(UploadedDocument).where(UploadedDocument.user_id == current_user.id)
    if q:
        stmt = stmt.where(UploadedDocument.original_filename.ilike(f"%{q.strip()}%"))
    docs = (await db.execute(stmt.order_by(UploadedDocument.created_at.desc()))).scalars().all()
    return [document_to_response(d) for d in docs]


@router.get("/documents/{document_id}/file")
async def download_uploaded_document_file(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    doc = (
        await db.execute(
            select(UploadedDocument).where(
                UploadedDocument.id == document_id,
                UploadedDocument.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    path = Path(doc.file_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored PDF file missing.")
    return FileResponse(
        path=str(path),
        media_type="application/pdf",
        filename=doc.original_filename,
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_uploaded_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    doc = (
        await db.execute(
            select(UploadedDocument).where(
                UploadedDocument.id == document_id,
                UploadedDocument.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    try:
        QdrantVectorStore().delete_by_document(document_id)
    except Exception as exc:
        logger.warning("qdrant_delete_on_doc_delete_failed", document_id=document_id, error=str(exc))

    path = Path(doc.file_path)
    if path.exists():
        path.unlink(missing_ok=True)
    await db.delete(doc)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/upload", response_model=UploadedDocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_paper_pdf(
    file: UploadFile = File(...),
    paper_id: str | None = Form(default=None),
    title: str | None = Form(default=None),
    extract_immediately: bool = Form(default=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UploadedDocumentResponse:
    content = await file.read()
    pdf_service = PdfService()
    try:
        # If no paper_id provided, create a library paper entry for the uploaded PDF
        linked_paper_id = paper_id
        if not linked_paper_id:
            repo = PaperRepository(db)
            inferred_title = (title or Path(file.filename or "Uploaded Paper").stem).replace("_", " ").strip()
            paper_orm = await repo.upsert_paper(
                {
                    "title": inferred_title,
                    "is_open_access": True,
                    "source_providers": ["user_upload"],
                }
            )
            linked_paper_id = paper_orm.id

        doc, _is_new = await pdf_service.save_uploaded_pdf(
            db,
            current_user,
            filename=file.filename or "uploaded_paper.pdf",
            content=content,
            paper_id=linked_paper_id,
            source_type="upload",
        )
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)

    if extract_immediately and doc.extraction_status != "completed":
        try:
            extracted = PdfExtractionService().extract_from_path(doc.file_path)
            sections_dicts = [s.to_dict() for s in extracted.sections]
            nlp_data = NlpService().extract_information(extracted.full_text, sections_dicts)
            doc.extracted_text = extracted.full_text
            doc.sections_json = sections_dicts
            doc.nlp_metadata = {
                **nlp_data,
                "document_completeness": extracted.completeness,
                "pdf_metadata": {k: v for k, v in extracted.pdf_metadata.items() if k != "abstract"},
            }
            comp_status = extracted.completeness.get("status")
            doc.extraction_status = (
                "failed" if comp_status in ("Extraction failed", "extraction_failed") else "completed"
            )
            await enrich_paper_from_pdf_metadata(db, doc.paper_id, extracted.pdf_metadata)
        except Exception as exc:
            doc.extraction_status = "failed"
            doc.extraction_error = str(exc)
        await db.commit()
        await db.refresh(doc)

    return document_to_response(doc)


@router.get("/{paper_id}", response_model=PaperResponse)
async def get_paper_details(
    paper_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaperResponse:
    paper = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one_or_none()
    if paper is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Paper not found.")
    return paper_orm_to_response(paper)


@router.get("/{paper_id}/download", response_model=PaperDownloadOutcome)
async def download_paper_pdf(
    paper_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaperDownloadOutcome:
    pdf_service = PdfService()
    try:
        return await pdf_service.download_authorized_paper_pdf(db, current_user, paper_id)
    except PaperPilotError as exc:
        raise_http_from_app_error(exc)

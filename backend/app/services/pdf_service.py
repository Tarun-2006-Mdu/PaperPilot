from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import DocumentValidationError, ResourceNotFoundError
from app.core.logging import get_logger
from app.database.models import Paper, UploadedDocument, User
from app.providers.base_provider import PaperSearchQuery
from app.providers.provider_manager import ProviderManager
from app.providers.unpaywall import UnpaywallProvider
from app.schemas.research import PaperDownloadOutcome, UploadedDocumentResponse

logger = get_logger(__name__)

PDF_MAGIC_BYTES = b"%PDF-"


def _safe_filename(original_name: str) -> str:
    stem = Path(original_name).stem
    clean_stem = re.sub(r"[^a-zA-Z0-9._-]", "_", stem)[:64] or "paper"
    return f"{uuid.uuid4().hex}_{clean_stem}.pdf"


def validate_pdf_bytes(content: bytes, max_bytes: int) -> int:
    """Validate PDF size, magic bytes, and structural openability via PyMuPDF. Returns page count."""
    if not content:
        raise DocumentValidationError("Uploaded file is empty.")
    if len(content) > max_bytes:
        raise DocumentValidationError(
            f"File size exceeds maximum allowed limit ({max_bytes // (1024 * 1024)} MB)."
        )
    if not content.lstrip()[:16].startswith(PDF_MAGIC_BYTES):
        raise DocumentValidationError("Invalid file format: missing %PDF- header.")

    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            page_count = doc.page_count
            if page_count <= 0:
                raise DocumentValidationError("PDF contains zero pages.")
            return page_count
    except DocumentValidationError:
        raise
    except Exception as exc:
        raise DocumentValidationError(f"Malformed or corrupted PDF file: {exc}") from exc


def document_to_response(doc: UploadedDocument) -> UploadedDocumentResponse:
    return UploadedDocumentResponse(
        id=doc.id,
        paper_id=doc.paper_id,
        original_filename=doc.original_filename,
        file_size_bytes=doc.file_size_bytes,
        sha256_hash=doc.sha256_hash,
        source_type=doc.source_type,
        source_url=doc.source_url,
        license_info=doc.license_info,
        page_count=doc.page_count,
        extraction_status=doc.extraction_status,
        extraction_error=doc.extraction_error,
        is_indexed_in_qdrant=doc.is_indexed_in_qdrant,
        chunk_count=doc.chunk_count,
        sections=doc.sections_json or [],
        nlp_metadata=doc.nlp_metadata or {},
        created_at=doc.created_at,
    )


class PdfService:
    """Manages safe PDF uploads, authorized open-access downloads, and duplicate detection."""

    def __init__(
        self,
        unpaywall: UnpaywallProvider | None = None,
        provider_manager: ProviderManager | None = None,
    ) -> None:
        self.settings = get_settings()
        self.unpaywall = unpaywall or UnpaywallProvider()
        self.provider_manager = provider_manager or ProviderManager()

    async def save_uploaded_pdf(
        self,
        db: AsyncSession,
        user: User,
        *,
        filename: str,
        content: bytes,
        paper_id: str | None = None,
        source_type: str = "upload",
        source_url: str | None = None,
        license_info: str | None = None,
    ) -> tuple[UploadedDocument, bool]:
        """Validate, deduplicate by SHA-256, and store PDF persistently. Returns (doc, is_new)."""
        page_count = validate_pdf_bytes(content, self.settings.max_upload_size_bytes)
        sha256_hash = hashlib.sha256(content).hexdigest()

        existing = (
            await db.execute(
                select(UploadedDocument).where(
                    UploadedDocument.user_id == user.id,
                    UploadedDocument.sha256_hash == sha256_hash,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False

        self.settings.ensure_storage_dirs()
        stored_name = _safe_filename(filename)
        dest_path = Path(self.settings.pdf_storage_dir).resolve() / stored_name
        dest_path.write_bytes(content)

        doc = UploadedDocument(
            user_id=user.id,
            paper_id=paper_id,
            original_filename=Path(filename).name[:255] or "document.pdf",
            stored_filename=stored_name,
            file_path=str(dest_path),
            file_size_bytes=len(content),
            sha256_hash=sha256_hash,
            mime_type="application/pdf",
            source_type=source_type,
            source_url=source_url,
            license_info=license_info,
            page_count=page_count,
            extraction_status="pending",
        )
        db.add(doc)
        await db.commit()
        await db.refresh(doc)
        logger.info("pdf_stored", document_id=doc.id, page_count=page_count, source_type=source_type)
        return doc, True

    async def _try_fetch_pdf_bytes(self, url: str) -> bytes | None:
        if not url or not url.startswith(("https://", "http://")):
            return None
        headers = {"User-Agent": "PaperPilotAI/0.1.0 (Open-Access Academic Client)"}
        try:
            async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
                response = await client.get(url, headers=headers)
                if response.status_code != 200:
                    return None
                content = response.content
                if len(content) > self.settings.max_upload_size_bytes:
                    return None
                if not content.lstrip()[:16].startswith(PDF_MAGIC_BYTES):
                    return None
                validate_pdf_bytes(content, self.settings.max_upload_size_bytes)
                return content
        except Exception as exc:
            logger.info("pdf_download_attempt_failed", url=url, error=str(exc))
            return None

    async def download_authorized_paper_pdf(
        self,
        db: AsyncSession,
        user: User,
        paper_id: str,
    ) -> PaperDownloadOutcome:
        """
        Attempt legal open-access PDF download from authorized URLs (arXiv, OA metadata, Unpaywall).
        Never bypasses paywalls; if unavailable, returns metadata links and accessible alternatives.
        """
        paper = (await db.execute(select(Paper).where(Paper.id == paper_id))).scalar_one_or_none()
        if paper is None:
            raise ResourceNotFoundError("Paper", paper_id)

        # Check if user already has a stored PDF for this paper
        existing_doc = (
            await db.execute(
                select(UploadedDocument).where(
                    UploadedDocument.user_id == user.id,
                    UploadedDocument.paper_id == paper.id,
                )
            )
        ).scalar_one_or_none()
        if existing_doc is not None:
            return PaperDownloadOutcome(
                paper_id=paper.id,
                status="existing",
                document=document_to_response(existing_doc),
                message="PDF is already available in your document library.",
                doi_url=f"https://doi.org/{paper.doi}" if paper.doi else None,
                publisher_url=paper.landing_url,
            )

        candidate_urls: list[tuple[str, str | None]] = []
        if paper.is_open_access and paper.pdf_url:
            candidate_urls.append((paper.pdf_url, paper.license_info))
        if paper.arxiv_id:
            candidate_urls.append((f"https://arxiv.org/pdf/{paper.arxiv_id}.pdf", "arXiv.org"))

        alt_oa_url: str | None = None
        if paper.doi:
            uw = await self.unpaywall.lookup_doi(paper.doi)
            if uw and uw.is_oa and uw.pdf_url:
                alt_oa_url = uw.pdf_url
                candidate_urls.append((uw.pdf_url, uw.license_info))

        for url, license_str in candidate_urls:
            content = await self._try_fetch_pdf_bytes(url)
            if content is not None:
                safe_title = re.sub(r"[^a-zA-Z0-9_-]", "_", paper.title)[:60] or "paper"
                doc, is_new = await self.save_uploaded_pdf(
                    db,
                    user,
                    filename=f"{safe_title}.pdf",
                    content=content,
                    paper_id=paper.id,
                    source_type="download",
                    source_url=url,
                    license_info=license_str or paper.license_info,
                )
                return PaperDownloadOutcome(
                    paper_id=paper.id,
                    status="downloaded" if is_new else "existing",
                    document=document_to_response(doc),
                    message="Legally available open-access PDF downloaded and verified.",
                    doi_url=f"https://doi.org/{paper.doi}" if paper.doi else None,
                    publisher_url=paper.landing_url,
                    alternative_open_access_url=alt_oa_url,
                )

        # Fallback: search for related papers with accessible open-access PDFs
        related_accessible: list[dict[str, Any]] = []
        try:
            search_q = PaperSearchQuery(
                query=paper.title,
                open_access_only=True,
                limit=8,
            )
            candidates, _, _ = await self.provider_manager.search(
                search_q, requested_providers=["openalex", "arxiv"]
            )
            for cand in candidates:
                if cand.pdf_url and cand.title.lower().strip() != paper.title.lower().strip():
                    related_accessible.append(
                        {
                            "title": cand.title,
                            "authors": [a.get("name") for a in cand.authors[:4]],
                            "publication_year": cand.publication_year,
                            "doi": cand.doi,
                            "pdf_url": cand.pdf_url,
                            "landing_url": cand.landing_url,
                            "source_providers": cand.source_providers,
                        }
                    )
                if len(related_accessible) >= 5:
                    break
        except Exception as exc:
            logger.warning("related_oa_lookup_failed", paper_id=paper.id, error=str(exc))

        return PaperDownloadOutcome(
            paper_id=paper.id,
            status="unavailable",
            document=None,
            message=(
                "No legally open-access PDF was available for direct download. "
                "Use the DOI or publisher link below, or explore related open-access papers."
            ),
            doi_url=f"https://doi.org/{paper.doi}" if paper.doi else None,
            publisher_url=paper.landing_url,
            alternative_open_access_url=alt_oa_url,
            recommended_accessible_papers=related_accessible,
        )

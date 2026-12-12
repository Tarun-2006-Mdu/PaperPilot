from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ResourceNotFoundError
from app.core.logging import get_logger
from app.database.models import (
    Paper,
    PaperComparison,
    PaperSummary,
    ResearchReport,
    UploadedDocument,
    User,
)
from app.database.repositories.paper_repo import PaperRepository

logger = get_logger(__name__)

NOT_REPORTED = "Not explicitly reported in the available research paper text."
LEGACY_NOT_REPORTED = "Not explicitly reported in the research paper."


def _esc(text: Any) -> str:
    s = str(text if text is not None else NOT_REPORTED)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _norm_val(val: Any) -> str:
    if val is None:
        return NOT_REPORTED
    s = str(val).strip()
    if not s or s == LEGACY_NOT_REPORTED:
        return NOT_REPORTED
    return s


def _doi_markup(doi: str | None, fallback_url: str | None = None) -> str:
    if doi and str(doi).strip():
        clean = str(doi).strip()
        url = f"https://doi.org/{clean}"
        return f'<a href="{_esc(url)}" color="#1d4ed8"><u>{_esc(clean)}</u></a>'
    if fallback_url and str(fallback_url).strip():
        u = str(fallback_url).strip()
        return f'<a href="{_esc(u)}" color="#1d4ed8"><u>{_esc(u)}</u></a>'
    return _esc(NOT_REPORTED)


def _draw_header_footer(canvas: Any, doc: Any, report_title: str) -> None:
    canvas.saveState()
    width, height = LETTER
    canvas.setFont("Helvetica-Bold", 8.5)
    canvas.setFillColor(colors.HexColor("#1e3a8a"))
    canvas.drawString(0.75 * inch, height - 0.52 * inch, "PaperPilot AI — Research Intelligence Platform")
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    canvas.drawRightString(width - 0.75 * inch, height - 0.52 * inch, "Academic Research Report")
    canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
    canvas.setLineWidth(0.5)
    canvas.line(0.75 * inch, height - 0.58 * inch, width - 0.75 * inch, height - 0.58 * inch)

    canvas.line(0.75 * inch, 0.58 * inch, width - 0.75 * inch, 0.58 * inch)
    short_title = (report_title[:72] + "...") if len(report_title) > 75 else report_title
    canvas.drawString(0.75 * inch, 0.42 * inch, short_title)
    canvas.drawRightString(width - 0.75 * inch, 0.42 * inch, f"Page {canvas.getPageNumber()}")
    canvas.restoreState()


def validate_report_data(
    *,
    title: str,
    papers: list[Paper],
    summaries_by_paper: dict[str, PaperSummary],
    docs_by_paper: dict[str, UploadedDocument],
) -> list[str]:
    """Validate report metadata, completeness, and section integrity before rendering PDF."""
    warnings: list[str] = []
    if not title or len(title.strip()) < 3:
        warnings.append("Report title is shorter than expected.")
    for paper in papers:
        label = (paper.title or "Untitled")[:50]
        if not paper.authors_json:
            warnings.append(f"'{label}': author metadata is not reported in available records.")
        if not paper.publication_year:
            warnings.append(f"'{label}': publication year is not reported.")
        if not paper.doi:
            warnings.append(f"'{label}': DOI is not reported.")
        doc_row = docs_by_paper.get(paper.id)
        summary = summaries_by_paper.get(paper.id)
        if doc_row and isinstance(doc_row.nlp_metadata, dict):
            comp = doc_row.nlp_metadata.get("document_completeness") or {}
            if comp.get("status") in (
                "Partial extraction",
                "OCR required",
                "Extraction failed",
                "partial_extraction",
                "ocr_required",
                "extraction_failed",
            ):
                warnings.append(
                    f"'{label}': {comp.get('label') or comp.get('status') or 'Partial extraction'} — "
                    f"{comp.get('warning') or 'analysis reflects only available extracted text.'}"
                )
        elif not summary and not paper.abstract:
            warnings.append(f"'{label}': neither abstract nor AI analysis is available.")
        if summary and isinstance(summary.structured_summary, dict):
            ss = summary.structured_summary
            ra = ss.get("research_analysis", {})
            ta = ss.get("technical_analysis", {})
            if (
                ra.get("research_objective")
                and ra.get("research_objective") == ta.get("proposed_methodology")
                and ra.get("research_objective") != NOT_REPORTED
            ):
                warnings.append(f"'{label}': duplicated content detected between objective and methodology.")
    return warnings


class ReportService:
    """Generates clean, academic PDF research reports using ReportLab."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def generate_pdf_report(
        self,
        db: AsyncSession,
        user: User,
        *,
        title: str,
        report_type: str,
        paper_ids: list[str],
        research_topic: str | None = None,
        comparison_id: str | None = None,
    ) -> ResearchReport:
        papers = (
            await db.execute(select(Paper).where(Paper.id.in_(paper_ids)))
        ).scalars().all()
        if not papers:
            raise ResourceNotFoundError("Paper", ", ".join(paper_ids))

        summaries_by_paper: dict[str, PaperSummary] = {}
        docs_by_paper: dict[str, UploadedDocument] = {}
        for p in papers:
            s = (
                await db.execute(
                    select(PaperSummary)
                    .where(PaperSummary.paper_id == p.id)
                    .order_by(PaperSummary.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if s:
                summaries_by_paper[p.id] = s

            d = (
                await db.execute(
                    select(UploadedDocument)
                    .where(UploadedDocument.paper_id == p.id)
                    .order_by(UploadedDocument.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if d:
                docs_by_paper[p.id] = d

        comparison: PaperComparison | None = None
        if comparison_id:
            comparison = (
                await db.execute(
                    select(PaperComparison).where(
                        PaperComparison.id == comparison_id,
                        PaperComparison.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()

        self.settings.ensure_storage_dirs()
        filename = f"report_{uuid.uuid4().hex}.pdf"
        out_path = Path(self.settings.report_storage_dir).resolve() / filename

        self._render_report_pdf(
            out_path=out_path,
            title=title,
            report_type=report_type,
            research_topic=research_topic,
            papers=list(papers),
            summaries_by_paper=summaries_by_paper,
            docs_by_paper=docs_by_paper,
            comparison=comparison,
        )

        size_bytes = out_path.stat().st_size
        report = ResearchReport(
            user_id=user.id,
            title=title,
            report_type=report_type,
            research_topic=research_topic,
            paper_ids=[p.id for p in papers],
            file_path=str(out_path),
            file_size_bytes=size_bytes,
            metadata_json={"comparison_id": comparison_id},
        )
        db.add(report)
        await db.commit()
        await db.refresh(report)
        logger.info("pdf_report_generated", report_id=report.id, size_bytes=size_bytes)
        return report

    async def generate_workflow_pdf_report(
        self,
        db: AsyncSession,
        user: User,
        *,
        workflow_id: str,
        state: dict[str, Any],
    ) -> ResearchReport:
        """Persist selected workflow paper and generate a downloadable ReportLab PDF from workflow state."""
        selected = state.get("selected_paper") or {}
        query = str(state.get("validated_query") or state.get("query") or "Research Workflow Review")
        report_title = str(
            state.get("report_title")
            or f"Research Report: {selected.get('title') or query}"
        )[:250]

        paper_ids: list[str] = []
        if selected.get("title"):
            repo = PaperRepository(db)
            paper_orm = await repo.upsert_paper(
                {
                    "title": selected["title"],
                    "abstract": selected.get("abstract"),
                    "authors": selected.get("authors") or [],
                    "publication_year": selected.get("publication_year"),
                    "publication_date": selected.get("publication_date"),
                    "venue": selected.get("venue"),
                    "doi": selected.get("doi"),
                    "arxiv_id": selected.get("arxiv_id"),
                    "semantic_scholar_id": selected.get("semantic_scholar_id"),
                    "openalex_id": selected.get("openalex_id"),
                    "citation_count": selected.get("citation_count"),
                    "is_open_access": bool(selected.get("is_open_access")),
                    "pdf_url": selected.get("pdf_url"),
                    "landing_url": selected.get("landing_url"),
                    "source_providers": selected.get("source_providers") or ["langgraph"],
                    "keywords": selected.get("keywords") or [],
                }
            )
            paper_ids.append(paper_orm.id)

        self.settings.ensure_storage_dirs()
        filename = f"workflow_report_{uuid.uuid4().hex}.pdf"
        out_path = Path(self.settings.report_storage_dir).resolve() / filename

        summary = state.get("summary") or {}
        nlp = state.get("nlp_extraction") or {}
        recs = state.get("recommendations") or []
        citations = state.get("validated_citations") or []

        self._render_workflow_pdf(
            out_path=out_path,
            title=report_title,
            research_topic=query,
            selected=selected,
            summary=summary,
            nlp=nlp,
            recommendations=recs,
            citations=citations,
        )

        size_bytes = out_path.stat().st_size
        report = ResearchReport(
            user_id=user.id,
            title=report_title,
            report_type="review",
            research_topic=query,
            paper_ids=paper_ids,
            file_path=str(out_path),
            file_size_bytes=size_bytes,
            metadata_json={"workflow_id": workflow_id},
        )
        db.add(report)
        await db.commit()
        await db.refresh(report)
        logger.info("workflow_pdf_report_generated", workflow_id=workflow_id, report_id=report.id, size_bytes=size_bytes)
        return report

    @staticmethod
    def _render_workflow_pdf(
        *,
        out_path: Path,
        title: str,
        research_topic: str,
        selected: dict[str, Any],
        summary: dict[str, Any],
        nlp: dict[str, Any],
        recommendations: list[dict[str, Any]],
        citations: list[dict[str, Any]],
    ) -> None:
        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=LETTER,
            rightMargin=0.75 * inch,
            leftMargin=0.75 * inch,
            topMargin=0.82 * inch,
            bottomMargin=0.75 * inch,
            title=title,
            author="PaperPilot – AI-Powered Research Intelligence Platform",
        )
        styles = getSampleStyleSheet()
        h1 = ParagraphStyle("WFTitle", parent=styles["Heading1"], fontSize=17, spaceAfter=8, textColor=colors.HexColor("#0f172a"))
        h2 = ParagraphStyle("WFH2", parent=styles["Heading2"], fontSize=12.5, spaceBefore=12, spaceAfter=5, textColor=colors.HexColor("#1e3a8a"))
        body = ParagraphStyle("WFBody", parent=styles["BodyText"], fontSize=9.5, leading=13.5, spaceAfter=4)
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        authors = ", ".join(
            a.get("name", "") for a in (selected.get("authors") or []) if isinstance(a, dict) and a.get("name")
        ) or NOT_REPORTED

        story: list[Any] = [
            Paragraph("<b>PaperPilot – AI-Powered Research Intelligence Platform</b>", body),
            Paragraph(_esc(title), h1),
            HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#cbd5e1")),
            Spacer(1, 6),
        ]

        meta_table = Table(
            [
                [Paragraph("<b>Metadata Field</b>", body), Paragraph("<b>Value</b>", body)],
                [Paragraph("Research Topic", body), Paragraph(_esc(research_topic), body)],
                [Paragraph("Paper Title", body), Paragraph(_esc(selected.get("title") or NOT_REPORTED), body)],
                [Paragraph("Authors (Source)", body), Paragraph(_esc(authors), body)],
                [Paragraph("Publication Year", body), Paragraph(_esc(selected.get("publication_year") or NOT_REPORTED), body)],
                [Paragraph("DOI / Source", body), Paragraph(_doi_markup(selected.get("doi"), selected.get("landing_url") or selected.get("pdf_url")), body)],
                [Paragraph("Generated Date", body), Paragraph(_esc(generated_at), body)],
            ],
            colWidths=[1.8 * inch, 5.2 * inch],
            repeatRows=1,
        )
        meta_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f8fafc")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.extend([meta_table, Spacer(1, 8)])

        story.append(Paragraph("Section 1: Abstract", h2))
        story.append(Paragraph(f"<b>Original Abstract (From Source):</b> {_esc(selected.get('abstract') or NOT_REPORTED)}", body))

        story.append(Paragraph("Section 2: Research Overview &amp; AI Synthesis", h2))
        story.append(Paragraph(f"<b>AI-Generated Synthesis:</b> {_esc(summary.get('summary') or NOT_REPORTED)}", body))
        story.append(Paragraph(f"<b>Research Objective (NLP):</b> {_esc('; '.join(nlp.get('research_objectives', [])) or NOT_REPORTED)}", body))
        story.append(Paragraph(f"<b>Research Problem (NLP):</b> {_esc('; '.join(nlp.get('research_problems', [])) or NOT_REPORTED)}", body))

        story.append(Paragraph("Section 3: Technical Analysis (Extracted Signals)", h2))
        story.append(
            Paragraph(
                f"<b>Algorithms:</b> {_esc(', '.join(nlp.get('algorithms', [])) or NOT_REPORTED)}<br/>"
                f"<b>Architectures:</b> {_esc(', '.join(nlp.get('model_architectures', [])) or NOT_REPORTED)}<br/>"
                f"<b>Datasets:</b> {_esc(', '.join(nlp.get('datasets', [])) or NOT_REPORTED)}<br/>"
                f"<b>Evaluation Metrics:</b> {_esc(', '.join(nlp.get('evaluation_metrics', [])) or NOT_REPORTED)}",
                body,
            )
        )

        story.append(Paragraph("Section 4: Results &amp; Findings", h2))
        story.append(Paragraph(f"<b>Key Findings:</b> {_esc('; '.join(nlp.get('important_findings', [])) or NOT_REPORTED)}", body))
        story.append(Paragraph(f"<b>Numerical Observations:</b> {_esc('; '.join(nlp.get('numerical_results', [])) or NOT_REPORTED)}", body))

        story.append(Paragraph("Section 5: Critical Evaluation", h2))
        story.append(Paragraph(f"<b>Limitations:</b> {_esc('; '.join(nlp.get('research_limitations', [])) or NOT_REPORTED)}", body))
        story.append(Paragraph(f"<b>Future Directions:</b> {_esc('; '.join(nlp.get('future_directions', [])) or NOT_REPORTED)}", body))

        if recommendations:
            story.append(Paragraph("Section 6: Related Research Recommendations", h2))
            for idx, rec in enumerate(recommendations[:6], start=1):
                story.append(
                    Paragraph(
                        f"[{idx}] <b>{_esc(rec.get('title'))}</b> ({_esc(rec.get('publication_year') or 'n.d.')}) — "
                        f"{_esc(rec.get('reason'))} | DOI: {_doi_markup(rec.get('doi'))}",
                        body,
                    )
                )

        story.append(Paragraph("Section 7: References &amp; Validated Citations", h2))
        if citations:
            for idx, cit in enumerate(citations[:8], start=1):
                story.append(
                    Paragraph(
                        f"[{idx}] {_esc(cit.get('paper_title'))}, Page {_esc(cit.get('page_number'))}: "
                        f"\"{_esc(cit.get('excerpt'))}\"",
                        body,
                    )
                )
        else:
            story.append(Paragraph(f"Source Link: {_doi_markup(selected.get('doi'), selected.get('landing_url') or selected.get('pdf_url'))}", body))

        doc.build(
            story,
            onFirstPage=lambda c, d: _draw_header_footer(c, d, title),
            onLaterPages=lambda c, d: _draw_header_footer(c, d, title),
        )

    @staticmethod
    def _render_report_pdf(
        *,
        out_path: Path,
        title: str,
        report_type: str,
        research_topic: str | None,
        papers: list[Paper],
        summaries_by_paper: dict[str, PaperSummary],
        docs_by_paper: dict[str, UploadedDocument],
        comparison: PaperComparison | None,
    ) -> None:
        doc = SimpleDocTemplate(
            str(out_path),
            pagesize=LETTER,
            rightMargin=0.75 * inch,
            leftMargin=0.75 * inch,
            topMargin=0.82 * inch,
            bottomMargin=0.75 * inch,
            title=title,
            author="PaperPilot – AI-Powered Research Intelligence Platform",
        )
        styles = getSampleStyleSheet()
        h1 = ParagraphStyle("PPTitle", parent=styles["Heading1"], fontSize=18, leading=22, spaceAfter=8, textColor=colors.HexColor("#0f172a"))
        h2 = ParagraphStyle("PPHeading2", parent=styles["Heading2"], fontSize=12.5, spaceBefore=12, spaceAfter=5, textColor=colors.HexColor("#1e3a8a"))
        h3 = ParagraphStyle("PPHeading3", parent=styles["Heading3"], fontSize=10.5, spaceBefore=8, spaceAfter=4, textColor=colors.HexColor("#334155"))
        body = ParagraphStyle("PPBody", parent=styles["BodyText"], fontSize=9.5, leading=13.5, spaceAfter=4)
        note_style = ParagraphStyle("PPNote", parent=styles["BodyText"], fontSize=8.5, leading=12, textColor=colors.HexColor("#475569"), spaceAfter=4)

        inferred_topic = research_topic or ", ".join(
            dict.fromkeys(p.research_domain for p in papers if p.research_domain)
        ) or papers[0].title
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        validation_warnings = validate_report_data(
            title=title,
            papers=papers,
            summaries_by_paper=summaries_by_paper,
            docs_by_paper=docs_by_paper,
        )

        # Cover & Metadata Section
        story: list[Any] = [
            Paragraph("<b>PaperPilot – AI-Powered Research Intelligence Platform</b>", body),
            Spacer(1, 4),
            Paragraph(_esc(title), h1),
            HRFlowable(width="100%", thickness=1, color=colors.HexColor("#1e3a8a")),
            Spacer(1, 8),
        ]

        primary = papers[0]
        primary_authors = ", ".join(
            a.get("name", "") for a in (primary.authors_json or []) if isinstance(a, dict) and a.get("name")
        ) or NOT_REPORTED
        primary_raw = primary.raw_metadata or {}
        primary_doc = docs_by_paper.get(primary.id)
        completeness_label = (
            (primary_doc.nlp_metadata or {}).get("document_completeness", {}).get("label")
            if primary_doc and isinstance(primary_doc.nlp_metadata, dict)
            else ("Extracted text" if primary_doc and primary_doc.extracted_text else "Metadata & Abstract only")
        )

        cover_rows = [
            [Paragraph("<b>Report Metadata</b>", body), Paragraph("<b>Details</b>", body)],
            [Paragraph("Report Type", body), Paragraph(_esc(report_type.title()), body)],
            [Paragraph("Research Topic", body), Paragraph(_esc(inferred_topic), body)],
            [Paragraph("Papers Included", body), Paragraph(_esc(len(papers)), body)],
            [Paragraph("Primary Paper Title", body), Paragraph(_esc(primary.title), body)],
            [Paragraph("Authors", body), Paragraph(_esc(primary_authors), body)],
            [Paragraph("Publication Year", body), Paragraph(_esc(primary.publication_year or NOT_REPORTED), body)],
            [Paragraph("Journal / Venue", body), Paragraph(_esc(primary.venue or NOT_REPORTED), body)],
            [
                Paragraph("Volume / Issue / Pages", body),
                Paragraph(
                    _esc(
                        f"Vol. {primary_raw.get('volume') or 'N/A'}, Issue {primary_raw.get('issue') or 'N/A'}, pp. {primary_raw.get('page_range') or 'N/A'}"
                    ),
                    body,
                ),
            ],
            [Paragraph("DOI", body), Paragraph(_doi_markup(primary.doi, primary.landing_url), body)],
            [Paragraph("Document Completeness", body), Paragraph(_esc(completeness_label), body)],
            [Paragraph("Generated Date", body), Paragraph(_esc(generated_at), body)],
        ]
        cover_table = Table(cover_rows, colWidths=[1.9 * inch, 5.1 * inch], repeatRows=1)
        cover_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f8fafc")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.extend([cover_table, Spacer(1, 8)])

        if validation_warnings:
            story.append(Paragraph("<b>Data Provenance &amp; Completeness Checks:</b>", note_style))
            for vw in validation_warnings[:8]:
                story.append(Paragraph(f"• {_esc(vw)}", note_style))

        for idx, paper in enumerate(papers, start=1):
            if idx > 1:
                story.append(PageBreak())

            authors = ", ".join(
                a.get("name", "") for a in (paper.authors_json or []) if isinstance(a, dict) and a.get("name")
            ) or NOT_REPORTED
            summary = summaries_by_paper.get(paper.id)
            doc_row = docs_by_paper.get(paper.id)
            nlp = (summary.nlp_extraction if summary else None) or (doc_row.nlp_metadata if doc_row else {}) or {}

            abstract_text = paper.abstract
            if not abstract_text and doc_row and doc_row.sections_json:
                for sec in doc_row.sections_json:
                    if sec.get("section_name") == "abstract" and sec.get("text"):
                        abstract_text = str(sec["text"])
                        break

            ss = (summary.structured_summary if summary else {}) or {}
            ov = ss.get("paper_overview", {})
            ra = ss.get("research_analysis", {})
            ta = ss.get("technical_analysis", {})
            res = ss.get("results", {})
            ca = ss.get("critical_analysis", {})
            ro = ss.get("research_opportunities", {})
            fc = ss.get("final_conclusion", {})
            comp_info = ss.get("document_completeness") or (
                (doc_row.nlp_metadata or {}).get("document_completeness")
                if doc_row and isinstance(doc_row.nlp_metadata, dict)
                else {}
            )

            story.append(Paragraph(f"Paper {idx}: {_esc(paper.title)}", h2))
            story.append(
                Paragraph(
                    f"<b>Authors (From Source):</b> {_esc(authors)}<br/>"
                    f"<b>Year:</b> {_esc(paper.publication_year or NOT_REPORTED)} | "
                    f"<b>Venue:</b> {_esc(paper.venue or ov.get('venue') or NOT_REPORTED)} | "
                    f"<b>Classification:</b> {_esc(ss.get('paper_type', 'experimental_research').replace('_', ' ').title())}<br/>"
                    f"<b>DOI:</b> {_doi_markup(paper.doi, paper.landing_url)} | "
                    f"<b>Completeness:</b> {_esc((comp_info or {}).get('label') or 'Metadata only')}",
                    body,
                )
            )
            if ss.get("completeness_warning"):
                story.append(Paragraph(f"<b>Completeness Notice:</b> {_esc(ss['completeness_warning'])}", note_style))

            # Section 1: Abstract
            story.append(Paragraph("Section 1: Abstract", h3))
            story.append(Paragraph(f"<b>Original Abstract (From Source Paper):</b> {_esc(_norm_val(abstract_text))}", body))
            story.append(Paragraph(f"<b>AI Summary Takeaways:</b> {_esc(_norm_val(fc.get('important_takeaways')))}", body))

            # Section 2: Research Overview
            story.append(Paragraph("Section 2: Research Overview", h3))
            story.append(Paragraph(f"<b>Research Motivation / Background:</b> {_esc(_norm_val(ra.get('research_motivation')))}", body))
            story.append(Paragraph(f"<b>Research Problem:</b> {_esc(_norm_val(ra.get('research_problem') or (' '.join(nlp.get('research_problems', [])) or None)))}", body))
            story.append(Paragraph(f"<b>Research Objectives:</b> {_esc(_norm_val(ra.get('research_objective') or (' '.join(nlp.get('research_objectives', [])) or None)))}", body))
            story.append(Paragraph(f"<b>Proposed Solution:</b> {_esc(_norm_val(ra.get('proposed_solution')))}", body))
            story.append(Paragraph(f"<b>Research Contributions:</b> {_esc(_norm_val(ra.get('research_contribution')))}", body))

            # Section 3: Technical Analysis
            story.append(Paragraph("Section 3: Technical Analysis", h3))
            tech_info = nlp.get("technical_information") or {}
            exp_info = nlp.get("experimental_information") or {}
            algos = _norm_val(ta.get("algorithms") or (", ".join(tech_info.get("algorithms") or nlp.get("algorithms") or []) or None))
            archs = _norm_val(ta.get("model_architecture") or (", ".join(tech_info.get("model_architectures") or nlp.get("model_architectures") or []) or None))
            techs = _norm_val(", ".join(tech_info.get("techniques") or nlp.get("techniques") or []) or None)
            datasets = _norm_val(ta.get("dataset") or (", ".join(exp_info.get("datasets") or nlp.get("datasets") or []) or None))
            metrics = _norm_val(ta.get("evaluation_metrics") or (", ".join(exp_info.get("evaluation_metrics") or nlp.get("evaluation_metrics") or []) or None))

            tech_table = Table(
                [
                    [Paragraph("<b>Technical Dimension</b>", body), Paragraph("<b>Extracted Evidence / AI Synthesis</b>", body)],
                    [Paragraph("Proposed Methodology", body), Paragraph(_esc(_norm_val(ta.get("proposed_methodology"))), body)],
                    [Paragraph("Algorithms", body), Paragraph(_esc(algos), body)],
                    [Paragraph("Model Architectures", body), Paragraph(_esc(archs), body)],
                    [Paragraph("Techniques", body), Paragraph(_esc(techs), body)],
                    [Paragraph("Datasets", body), Paragraph(_esc(datasets), body)],
                    [Paragraph("Experimental Setup", body), Paragraph(_esc(_norm_val(ta.get("experimental_setup"))), body)],
                    [Paragraph("Evaluation Metrics", body), Paragraph(_esc(metrics), body)],
                ],
                colWidths=[1.85 * inch, 5.15 * inch],
                repeatRows=1,
            )
            tech_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f8fafc")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("PADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.extend([tech_table, Spacer(1, 6)])

            # Section 4: Results and Findings
            story.append(Paragraph("Section 4: Results and Findings", h3))
            num_obs = _norm_val(res.get("important_numerical_observations") or (" | ".join(nlp.get("numerical_results", [])) or None))
            story.append(Paragraph(f"<b>Key Findings:</b> {_esc(_norm_val(res.get('key_findings') or (' '.join(nlp.get('important_findings', [])) or None)))}", body))
            story.append(Paragraph(f"<b>Performance Results:</b> {_esc(_norm_val(res.get('performance_results')))}", body))
            story.append(Paragraph(f"<b>Numerical Observations (With Source Context):</b> {_esc(num_obs)}", body))
            story.append(Paragraph(f"<b>Comparison with Previous Research:</b> {_esc(_norm_val(res.get('comparison_with_previous_research')))}", body))

            # Section 5: Critical Evaluation
            story.append(Paragraph("Section 5: Critical Evaluation", h3))
            story.append(Paragraph(f"<b>Research Strengths:</b> {_esc(_norm_val(ca.get('research_strengths')))}", body))
            story.append(Paragraph(f"<b>Author-Stated Limitations:</b> {_esc(_norm_val(ca.get('author_stated_limitations') or ca.get('research_limitations')))}", body))
            story.append(Paragraph(f"<b>AI-Inferred Limitations:</b> {_esc(_norm_val(ca.get('inferred_limitations')))}", body))
            story.append(Paragraph(f"<b>Identified Research Gaps:</b> {_esc(_norm_val(ro.get('identified_research_gaps')))}", body))
            story.append(Paragraph(f"<b>Missing Experimental Evidence:</b> {_esc(_norm_val(ca.get('missing_experimental_evidence')))}", body))
            story.append(Paragraph(f"<b>Future Research Directions:</b> {_esc(_norm_val(ro.get('future_research_directions') or (' '.join(nlp.get('future_directions', [])) or None)))}", body))

            # Section 6: Conclusion
            story.append(Paragraph("Section 6: Conclusion", h3))
            story.append(Paragraph(f"<b>Overall Contribution &amp; Synthesis:</b> {_esc(_norm_val(fc.get('overall_contribution')))}", body))
            story.append(Paragraph(f"<b>Practical Applications:</b> {_esc(_norm_val(fc.get('practical_applications')))}", body))

            # Section 7: Citations (Paper-level)
            if summary and summary.citations_used:
                story.append(Paragraph("<b>Page-Level Source Citations:</b>", note_style))
                for cit in summary.citations_used[:8]:
                    story.append(Paragraph(f"• {_esc(cit)}", note_style))

        if comparison:
            story.append(Paragraph("Comparative Cross-Paper Analysis", h2))
            story.append(Paragraph(_esc(comparison.narrative_analysis), body))
            rows = (comparison.comparison_matrix or {}).get("rows") or []
            comp_papers = (comparison.comparison_matrix or {}).get("papers") or []
            if rows and comp_papers:
                shown_papers = comp_papers[:4]
                dim_w = 1.4 * inch
                per_paper_w = (7.0 * inch - dim_w) / max(1, len(shown_papers))
                table_data = [[Paragraph("<b>Dimension</b>", body)] + [Paragraph(f"<b>{_esc(cp['title'][:35])}</b>", body) for cp in shown_papers]]
                for row in rows[:13]:
                    dim_label = row["dimension"].replace("_", " ").title()
                    vals = row.get("values", {})
                    table_data.append(
                        [Paragraph(f"<b>{_esc(dim_label)}</b>", body)]
                        + [Paragraph(_esc(_norm_val(vals.get(cp["paper_id"]))[:220]), body) for cp in shown_papers]
                    )
                tbl = Table(table_data, colWidths=[dim_w] + [per_paper_w] * len(shown_papers), repeatRows=1)
                tbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("PADDING", (0, 0), (-1, -1), 5),
                        ]
                    )
                )
                story.append(Spacer(1, 6))
                story.append(tbl)

        # Section 7: Global References & Source Links
        story.append(Paragraph("Section 7: References &amp; Source Links", h2))
        for idx, paper in enumerate(papers, start=1):
            authors = ", ".join(
                a.get("name", "") for a in (paper.authors_json or []) if isinstance(a, dict) and a.get("name")
            ) or NOT_REPORTED
            raw_meta = paper.raw_metadata or {}
            story.append(
                Paragraph(
                    f"[{idx}] {_esc(authors)} ({_esc(paper.publication_year or 'n.d.')}). "
                    f"<i>{_esc(paper.title)}</i>. {_esc(paper.venue or '')} "
                    f"DOI/Link: {_doi_markup(paper.doi, paper.landing_url or paper.pdf_url)}",
                    body,
                )
            )
            refs = raw_meta.get("references") or []
            for r_idx, ref_line in enumerate(refs[:6], start=1):
                story.append(Paragraph(f"&nbsp;&nbsp;&nbsp;&nbsp;({idx}.{r_idx}) {_esc(ref_line)}", note_style))

        doc.build(
            story,
            onFirstPage=lambda c, d: _draw_header_footer(c, d, title),
            onLaterPages=lambda c, d: _draw_header_footer(c, d, title),
        )

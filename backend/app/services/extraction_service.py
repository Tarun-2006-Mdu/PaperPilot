from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF

from app.core.logging import get_logger

logger = get_logger(__name__)

PARTIAL_EXTRACTION_WARNING = (
    "Only partial research paper content is available. "
    "The generated analysis may not represent the complete original publication."
)

# Support Arabic numerals (1., 1.2), Roman numerals (I., II.), and uppercase/titlecase headings
_NUM_PREFIX = r"(?:(?:\d+(?:\.\d+)*|[IVXLCDM]+)\.?\s+)?"

SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("abstract", re.compile(rf"^\s*{_NUM_PREFIX}(abstract|summary)\b", re.IGNORECASE)),
    ("introduction", re.compile(rf"^\s*{_NUM_PREFIX}(introduction|overview|motivation)\b", re.IGNORECASE)),
    (
        "literature_review",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(related\s+work|literature\s+review|background|preliminaries|prior\s+work)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "methodology",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(methodology|methods?|materials\s+and\s+methods|problem\s+formulation)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "proposed_approach",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(proposed\s+approach|proposed\s+method|approach|architecture|model|framework|system\s+design|algorithm)\b",
            re.IGNORECASE,
        ),
    ),
    ("dataset", re.compile(rf"^\s*{_NUM_PREFIX}(datasets?|data\s+collection|benchmarks?|corpus)\b", re.IGNORECASE)),
    (
        "experiments",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(experiments?|experimental\s+setup|evaluation|implementation\s+details|empirical\s+evaluation)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "results",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(results?|findings|empirical\s+results|experimental\s+results|main\s+results)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "discussion",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(discussion|analysis|ablation\s+stud(?:y|ies)|theoretical\s+analysis)\b",
            re.IGNORECASE,
        ),
    ),
    ("limitations", re.compile(rf"^\s*{_NUM_PREFIX}(limitations?|threats\s+to\s+validity|broader\s+impact)\b", re.IGNORECASE)),
    (
        "conclusion",
        re.compile(
            rf"^\s*{_NUM_PREFIX}(conclusions?|concluding\s+remarks|future\s+work|future\s+directions)\b",
            re.IGNORECASE,
        ),
    ),
    ("references", re.compile(rf"^\s*{_NUM_PREFIX}(references|bibliography)\b", re.IGNORECASE)),
]


@dataclass
class ExtractedSection:
    section_name: str
    page_start: int
    page_end: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "section_name": self.section_name,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "text": self.text,
            "char_count": len(self.text),
        }


@dataclass
class ExtractedDocument:
    page_count: int
    pages: list[dict[str, Any]] = field(default_factory=list)
    full_text: str = ""
    sections: list[ExtractedSection] = field(default_factory=list)
    used_ocr: bool = False
    warnings: list[str] = field(default_factory=list)
    pdf_metadata: dict[str, Any] = field(default_factory=dict)
    completeness: dict[str, Any] = field(default_factory=dict)


def clean_page_text(raw_text: str) -> str:
    """Clean PyMuPDF extraction artifacts, ligatures, and broken lines while preserving math symbols."""
    if not raw_text:
        return ""
    text = (
        raw_text.replace("\ufb01", "fi")
        .replace("\ufb02", "fl")
        .replace("\ufb00", "ff")
        .replace("\ufb03", "ffi")
        .replace("\ufb04", "ffl")
    )
    # Fix soft hyphen line wraps (e.g. "opti-\nmization" -> "optimization")
    text = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", text)
    # Remove null bytes and non-printable control chars except newline/tab
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    # Collapse excessive horizontal spaces
    text = re.sub(r"[ \t]{2,}", " ", text)
    # Collapse 3+ consecutive newlines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def strip_repeating_headers_footers(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove repeating page headers/footers and standalone page numbers across multi-page PDFs."""
    if len(pages) < 3:
        return pages

    edge_counter: Counter[str] = Counter()
    for p in pages:
        lines = [ln.strip() for ln in (p.get("text") or "").splitlines() if ln.strip()]
        for candidate in lines[:2] + lines[-2:]:
            if len(candidate) <= 120:
                edge_counter[candidate] += 1

    repeating = {line for line, count in edge_counter.items() if count >= max(3, len(pages) // 2)}
    cleaned_pages: list[dict[str, Any]] = []
    for p in pages:
        kept_lines: list[str] = []
        lines = (p.get("text") or "").splitlines()
        for idx, ln in enumerate(lines):
            stripped = ln.strip()
            is_edge = idx < 2 or idx >= len(lines) - 2
            if is_edge and (stripped in repeating or re.fullmatch(r"(?:page\s*)?\d{1,4}", stripped, re.I)):
                continue
            kept_lines.append(ln)
        cleaned_pages.append({"page_number": p["page_number"], "text": "\n".join(kept_lines).strip()})
    return cleaned_pages


def reconstruct_broken_sentences(text: str) -> str:
    """Rejoin mid-sentence line wraps while preserving headings, bullets, captions, and paragraph breaks."""
    lines = text.splitlines()
    rebuilt: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            rebuilt.append("")
            continue
        if (
            rebuilt
            and rebuilt[-1]
            and not rebuilt[-1].endswith((".", "!", "?", ":", ";"))
            and not detect_heading(stripped)
            and not re.match(r"^(?:[-*•]|\d+[.)]|\[(?:Table|Page)|Figure\s+\d+|Fig\.\s*\d+)", stripped, re.I)
            and re.match(r"^[a-z0-9,(]", stripped)
        ):
            if rebuilt[-1].endswith("-") and not rebuilt[-1].endswith("--"):
                rebuilt[-1] = f"{rebuilt[-1][:-1]}{stripped}"
            else:
                rebuilt[-1] = f"{rebuilt[-1]} {stripped}"
        else:
            rebuilt.append(stripped)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(rebuilt)).strip()


def detect_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 85:
        return None
    if stripped.endswith(".") and len(stripped.split()) > 6:
        return None
    for section_name, pattern in SECTION_PATTERNS:
        if pattern.match(stripped):
            return section_name
    return None


def segment_pages_into_sections(pages: list[dict[str, Any]]) -> list[ExtractedSection]:
    """Segment extracted pages into canonical academic sections with page ranges."""
    sections: list[ExtractedSection] = []
    current_name = "front_matter"
    current_start = 1
    current_end = 1
    buffer: list[str] = []

    for page_info in pages:
        page_num = int(page_info["page_number"])
        lines = (page_info.get("text") or "").splitlines()
        buffer.append(f"[Page {page_num}]")
        for line in lines:
            detected = detect_heading(line)
            if detected and detected != current_name:
                joined = "\n".join(buffer).strip()
                if joined and joined != f"[Page {page_num}]":
                    sections.append(
                        ExtractedSection(
                            section_name=current_name,
                            page_start=current_start,
                            page_end=current_end,
                            text=joined,
                        )
                    )
                current_name = detected
                current_start = page_num
                current_end = page_num
                buffer = [f"[Page {page_num}]", line]
            else:
                buffer.append(line)
                current_end = page_num

    trailing = "\n".join(buffer).strip()
    if trailing:
        sections.append(
            ExtractedSection(
                section_name=current_name,
                page_start=current_start,
                page_end=current_end,
                text=trailing,
            )
        )
    return sections


def _parse_authors_from_front_matter(page1_text: str, title: str | None) -> list[dict[str, Any]]:
    """Parse multiple authors from Page 1 front matter lines prior to Abstract."""
    lines = [ln.strip() for ln in page1_text.splitlines() if ln.strip()]
    candidate_lines: list[str] = []
    passed_title = not bool(title)

    for ln in lines[:20]:
        if re.match(r"^(abstract|summary|keywords?|index terms|1\.?\s+introduction|i\.?\s+introduction)\b", ln, re.I):
            break
        if title and not passed_title:
            if ln.lower() in title.lower() or title.lower() in ln.lower():
                passed_title = True
            continue
        if "@" in ln or re.search(r"\b(university|institute|department|college|school|laboratory|lab|inc\.|corp\.|http)\b", ln, re.I):
            continue
        if re.search(r"\b(doi:|issn|isbn|volume|vol\.|issue|accepted|published|received)\b", ln, re.I):
            continue
        if 3 <= len(ln) <= 140:
            candidate_lines.append(ln)

    raw_author_block = ", ".join(candidate_lines[:4])
    # Clean superscript markers like "Ada Lovelace1, Alan Turing2"
    raw_author_block = re.sub(r"(?<=[A-Za-z])[0-9*†‡§]+(?=\s|,|$)", "", raw_author_block)
    tokens = re.split(r"\s*(?:,\s*and\s+|\s+and\s+|,\s*|;\s*|\s*&\s*)", raw_author_block)

    authors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tok in tokens:
        cleaned_tok = re.sub(r"^(?:and|&)\s+", "", tok.strip(), flags=re.IGNORECASE)
        name = re.sub(r"\s+", " ", cleaned_tok).strip(" .*†‡")
        words = name.split()
        if (
            2 <= len(words) <= 5
            and all(re.match(r"^[A-Z][A-Za-z.'-]+$", w) for w in words)
            and name.lower() not in seen
        ):
            seen.add(name.lower())
            authors.append({"name": name})
    return authors[:20]


def extract_pdf_bibliographic_metadata(
    doc_meta: dict[str, Any],
    pages: list[dict[str, Any]],
    sections: list[ExtractedSection],
) -> dict[str, Any]:
    """Extract bibliographic metadata (all authors, year, venue, volume/issue, pages, DOI, abstract, references)."""
    first_pages_text = "\n".join(p.get("text", "") for p in pages[:2])
    page1_text = pages[0].get("text", "") if pages else ""

    meta_title = (doc_meta.get("title") or "").strip()
    if meta_title.lower() in {"", "untitled", "microsoft word", "latex"} or len(meta_title) < 5:
        meta_title = ""
        p1_lines = [ln.strip() for ln in page1_text.splitlines() if ln.strip()]
        title_lines = []
        for ln in p1_lines[:8]:
            if re.match(r"^(abstract|arxiv:|doi:|https?://|keywords?)", ln, re.IGNORECASE):
                break
            if "@" in ln or len(ln) < 4:
                continue
            title_lines.append(ln)
            if len(" ".join(title_lines)) > 95 or len(title_lines) >= 2:
                break
        meta_title = " ".join(title_lines).strip()

    # Extract all authors: combine embedded PDF metadata + front-matter multi-author parsing
    authors: list[dict[str, Any]] = []
    meta_author = (doc_meta.get("author") or "").strip()
    if meta_author and meta_author.lower() not in {"unknown", "anonymous"}:
        parts = re.split(r"[;,]|\band\b", meta_author)
        authors = [{"name": p.strip()} for p in parts if 2 <= len(p.strip()) <= 80][:20]

    front_authors = _parse_authors_from_front_matter(page1_text, meta_title)
    if len(front_authors) > len(authors):
        authors = front_authors

    doi_match = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", first_pages_text)
    doi = doi_match.group(1).rstrip(".,;)") if doi_match else None

    year: int | None = None
    year_match = re.search(r"\b(19[89]\d|20[0-2]\d)\b", first_pages_text)
    if year_match:
        year = int(year_match.group(1))
    elif doc_meta.get("creationDate"):
        cm = re.search(r"D:(\d{4})", str(doc_meta["creationDate"]))
        if cm:
            yr = int(cm.group(1))
            if 1950 <= yr <= 2030:
                year = yr

    # Venue, volume, issue, page range
    venue_match = re.search(
        r"\b(?:Proceedings of|IEEE|ACM|Springer|Elsevier|Nature|Science|Journal of|Transactions on|Conference on)\s+[^\n]{4,90}",
        first_pages_text,
        re.IGNORECASE,
    )
    venue = venue_match.group(0).strip(" .,;") if venue_match else None

    vol_issue_match = re.search(
        r"\bVol(?:ume)?\.?\s*(\d+)(?:[,;\s]+(?:No\.?|Issue)\s*(\d+))?",
        first_pages_text,
        re.IGNORECASE,
    )
    volume = vol_issue_match.group(1) if vol_issue_match else None
    issue = vol_issue_match.group(2) if vol_issue_match and vol_issue_match.group(2) else None

    page_range_match = re.search(r"\bpp\.?\s*(\d{1,5}\s*[-–]\s*\d{1,5})", first_pages_text, re.IGNORECASE)
    page_range = page_range_match.group(1).replace(" ", "") if page_range_match else None

    abstract: str | None = None
    references: list[str] = []
    for sec in sections:
        if sec.section_name == "abstract" and abstract is None:
            cleaned_abs = re.sub(r"\[Page \d+\]", "", sec.text)
            cleaned_abs = re.sub(r"^\s*abstract[:\s]*", "", cleaned_abs, flags=re.IGNORECASE).strip()
            if len(cleaned_abs) > 40:
                abstract = cleaned_abs[:4000]
        elif sec.section_name == "references":
            ref_lines = [
                re.sub(r"\[Page \d+\]", "", ln).strip()
                for ln in sec.text.splitlines()
                if len(ln.strip()) > 20 and not re.match(r"^(?:references|bibliography)$", ln.strip(), re.I)
            ]
            references = ref_lines[:40]

    keywords_raw = (doc_meta.get("keywords") or "").strip()
    if not keywords_raw:
        kw_match = re.search(r"(?:Keywords?|Index Terms)\s*[:—-]\s*([^\n]+)", first_pages_text, re.IGNORECASE)
        if kw_match:
            keywords_raw = kw_match.group(1)
    keywords = [k.strip(" .;") for k in re.split(r"[;,]", keywords_raw) if k.strip()][:15] if keywords_raw else []

    return {
        "title": meta_title or None,
        "authors": authors,
        "doi": doi,
        "publication_year": year,
        "venue": venue,
        "volume": volume,
        "issue": issue,
        "page_range": page_range,
        "abstract": abstract,
        "keywords": keywords,
        "references": references,
        "metadata_source": "pdf",
    }


def assess_document_completeness(
    *,
    page_count: int,
    pages: list[dict[str, Any]],
    sections: list[ExtractedSection],
    ocr_required_pages: list[int],
    used_ocr: bool,
) -> dict[str, Any]:
    """Detect complete vs partial extraction, OCR requirements, and missing academic sections."""
    section_names = {s.section_name for s in sections}
    total_chars = sum(len(p.get("text") or "") for p in pages)
    low_text_pages = [p["page_number"] for p in pages if len((p.get("text") or "").strip()) < 40]
    issues: list[str] = []

    if total_chars < 50:
        status = "OCR required" if ocr_required_pages else "Extraction failed"
        return {
            "status": status,
            "label": status,
            "is_complete": False,
            "warning": PARTIAL_EXTRACTION_WARNING,
            "issues": ["Document contains little or no extractable text; OCR is required."],
            "ocr_required_pages": ocr_required_pages,
            "failed_pages": low_text_pages,
            "detected_sections": sorted(section_names),
        }

    if ocr_required_pages and not used_ocr:
        issues.append(f"Scanned/low-text pages requiring OCR: {ocr_required_pages}")
    if "abstract" not in section_names:
        issues.append("Abstract section was not clearly detected.")
    if "conclusion" not in section_names and "discussion" not in section_names:
        issues.append("Conclusion/discussion section was not detected.")
    if "references" not in section_names:
        issues.append("References section was not detected.")

    # Check abrupt truncation on multi-page documents
    last_text = next((p["text"].strip() for p in reversed(pages) if (p.get("text") or "").strip()), "")
    if page_count >= 2 and last_text and not last_text.endswith((".", "!", "?", ")", "]")) and "references" not in section_names:
        issues.append("Document text ends abruptly without terminal punctuation or references.")

    if ocr_required_pages and len(ocr_required_pages) >= max(1, page_count // 2) and not used_ocr:
        status = "OCR required"
        is_complete = False
    elif len(low_text_pages) > 0 or len(issues) >= 2 or (page_count <= 2 and total_chars < 1500 and "references" not in section_names):
        status = "Partial extraction"
        is_complete = False
    else:
        status = "Complete extraction"
        is_complete = True

    return {
        "status": status,
        "label": status,
        "is_complete": is_complete,
        "warning": None if is_complete else PARTIAL_EXTRACTION_WARNING,
        "issues": issues,
        "ocr_required_pages": ocr_required_pages,
        "failed_pages": low_text_pages,
        "detected_sections": sorted(section_names),
    }


class PdfExtractionService:
    """Extracts structured, page-numbered text, tables, metadata, and completeness signals from PDFs."""

    def extract_from_path(
        self,
        file_path: str | Path,
        *,
        use_ocr_if_needed: bool = True,
    ) -> ExtractedDocument:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {path}")

        pages: list[dict[str, Any]] = []
        warnings: list[str] = []
        used_ocr = False
        ocr_required_pages: list[int] = []
        raw_meta: dict[str, Any] = {}

        with fitz.open(path) as doc:
            raw_meta = dict(doc.metadata or {})
            page_count = doc.page_count
            for idx in range(page_count):
                page_num = idx + 1
                page = doc.load_page(idx)
                raw = page.get_text("text") or ""
                cleaned = clean_page_text(raw)

                if len(cleaned) < 40:
                    ocr_attempted = self._try_ocr_page(page) if use_ocr_if_needed else None
                    if ocr_attempted and len(ocr_attempted.strip()) >= 40:
                        cleaned = clean_page_text(ocr_attempted)
                        used_ocr = True
                    else:
                        ocr_required_pages.append(page_num)

                # Extract tables when feasible via PyMuPDF
                table_blocks = self._extract_tables_text(page)
                if table_blocks:
                    cleaned = f"{cleaned}\n\n{table_blocks}".strip()

                pages.append(
                    {
                        "page_number": page_num,
                        "text": reconstruct_broken_sentences(cleaned),
                    }
                )

        pages = strip_repeating_headers_footers(pages)
        total_chars = sum(len(p["text"]) for p in pages)
        if total_chars < 50:
            warnings.append("Minimal extractable text found; OCR is required for scanned pages.")

        full_text = "\n\n".join(
            f"[Page {p['page_number']}]\n{p['text']}" for p in pages if p["text"]
        )
        sections = segment_pages_into_sections(pages)
        bib_meta = extract_pdf_bibliographic_metadata(raw_meta, pages, sections)
        completeness = assess_document_completeness(
            page_count=page_count,
            pages=pages,
            sections=sections,
            ocr_required_pages=ocr_required_pages,
            used_ocr=used_ocr,
        )
        if completeness.get("warning"):
            warnings.append(str(completeness["warning"]))

        logger.info(
            "pdf_extracted",
            page_count=page_count,
            section_count=len(sections),
            used_ocr=used_ocr,
            total_chars=total_chars,
            completeness_status=completeness["status"],
        )
        return ExtractedDocument(
            page_count=page_count,
            pages=pages,
            full_text=full_text,
            sections=sections,
            used_ocr=used_ocr,
            warnings=list(dict.fromkeys(warnings)),
            pdf_metadata=bib_meta,
            completeness=completeness,
        )

    @staticmethod
    def _extract_tables_text(page: fitz.Page) -> str:
        try:
            finder = page.find_tables()
            tables = getattr(finder, "tables", None) or []
            if not tables:
                return ""
            blocks: list[str] = []
            for idx, tbl in enumerate(tables[:4], start=1):
                rows = tbl.extract()
                if not rows:
                    continue
                formatted_rows = [
                    " | ".join(str(cell or "").replace("\n", " ").strip() for cell in row)
                    for row in rows[:15]
                ]
                blocks.append(f"[Table {idx}]\n" + "\n".join(formatted_rows))
            return "\n\n".join(blocks)
        except Exception:
            return ""

    @staticmethod
    def _try_ocr_page(page: fitz.Page) -> str | None:
        try:
            import io

            import pytesseract
            from PIL import Image

            pix = page.get_pixmap(dpi=200)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            return pytesseract.image_to_string(img)
        except Exception:
            return None

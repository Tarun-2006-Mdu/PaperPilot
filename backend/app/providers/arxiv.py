from __future__ import annotations

import re
from typing import Any

import defusedxml.ElementTree as ET
import httpx

from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger
from app.database.repositories.paper_repo import normalize_arxiv_id, normalize_doi
from app.providers.base_provider import BaseAcademicProvider, NormalizedPaper, PaperSearchQuery

logger = get_logger(__name__)

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"


class ArxivProvider(BaseAcademicProvider):
    """Public arXiv Atom API adapter for CS, AI, ML, NLP, and scientific preprints."""

    provider_name = "arxiv"

    @staticmethod
    def _clean_whitespace(text: str | None) -> str | None:
        if not text:
            return None
        return re.sub(r"\s+", " ", text).strip() or None

    @classmethod
    def _parse_entry(cls, entry: Any) -> NormalizedPaper | None:
        title = cls._clean_whitespace(entry.findtext(f"{ATOM_NS}title"))
        if not title:
            return None

        raw_id = entry.findtext(f"{ATOM_NS}id") or ""
        arxiv_id = normalize_arxiv_id(raw_id)
        abstract = cls._clean_whitespace(entry.findtext(f"{ATOM_NS}summary"))
        published = (entry.findtext(f"{ATOM_NS}published") or "").strip()
        pub_date = published[:10] if len(published) >= 10 else None
        pub_year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None

        doi_text = entry.findtext(f"{ARXIV_NS}doi")
        doi = normalize_doi(doi_text)
        journal_ref = cls._clean_whitespace(entry.findtext(f"{ARXIV_NS}journal_ref"))

        authors = []
        for author_el in entry.findall(f"{ATOM_NS}author"):
            name = cls._clean_whitespace(author_el.findtext(f"{ATOM_NS}name"))
            if name:
                aff = cls._clean_whitespace(author_el.findtext(f"{ARXIV_NS}affiliation"))
                authors.append({"name": name, "affiliation": aff})

        categories = []
        for cat_el in entry.findall(f"{ATOM_NS}category"):
            term = cat_el.attrib.get("term")
            if term:
                categories.append(term)

        pdf_url: str | None = None
        landing_url: str | None = raw_id or None
        for link_el in entry.findall(f"{ATOM_NS}link"):
            if link_el.attrib.get("title") == "pdf" or link_el.attrib.get("type") == "application/pdf":
                pdf_url = link_el.attrib.get("href")
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

        return NormalizedPaper(
            title=title,
            abstract=abstract,
            authors=authors,
            publication_year=pub_year,
            publication_date=pub_date,
            venue=journal_ref or "arXiv",
            publication_type="preprint",
            research_domain=categories[0] if categories else None,
            doi=doi,
            arxiv_id=arxiv_id,
            is_open_access=True,
            pdf_url=pdf_url,
            landing_url=landing_url,
            license_info="arXiv.org perpetual, non-exclusive license",
            source_providers=["arxiv"],
            keywords=categories,
            raw_metadata={"arxiv_id": arxiv_id, "categories": categories},
        )

    async def search(self, query: PaperSearchQuery) -> list[NormalizedPaper]:
        terms = [f"all:{query.query.strip()}"]
        if query.author:
            terms.append(f"au:{query.author.strip()}")
        if query.keywords:
            for kw in query.keywords[:3]:
                if kw.strip():
                    terms.append(f"all:{kw.strip()}")
        search_query = " AND ".join(terms)

        params: dict[str, str | int] = {
            "search_query": search_query,
            "start": max(query.offset, 0),
            "max_results": min(max(query.limit, 1), 50),
            "sortBy": "relevance",
            "sortOrder": "descending",
        }

        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                response = await client.get(ARXIV_API_URL, params=params)
        except httpx.HTTPError as exc:
            raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc

        logger.info("arxiv_search", status_code=response.status_code)
        if response.status_code != 200:
            raise ExternalProviderError(
                self.provider_name, f"arXiv API returned status {response.status_code}"
            )

        try:
            root = ET.fromstring(response.text)
        except Exception as exc:
            raise ExternalProviderError(self.provider_name, f"Malformed XML from arXiv: {exc}") from exc

        papers: list[NormalizedPaper] = []
        for entry in root.findall(f"{ATOM_NS}entry"):
            parsed = self._parse_entry(entry)
            if parsed is None:
                continue
            if query.year_from and parsed.publication_year and parsed.publication_year < query.year_from:
                continue
            if query.year_to and parsed.publication_year and parsed.publication_year > query.year_to:
                continue
            papers.append(parsed)
        return papers

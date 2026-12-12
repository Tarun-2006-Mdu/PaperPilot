from __future__ import annotations

import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger
from app.database.repositories.paper_repo import normalize_arxiv_id, normalize_doi
from app.providers.base_provider import BaseAcademicProvider, NormalizedPaper, PaperSearchQuery

logger = get_logger(__name__)

OPENALEX_BASE_URL = "https://api.openalex.org"


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """Reconstruct plaintext abstract from OpenAlex abstract_inverted_index."""
    if not inverted_index:
        return None
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for pos in idxs:
            positions[pos] = word
    if not positions:
        return None
    max_pos = max(positions.keys())
    words = [positions.get(i, "") for i in range(max_pos + 1)]
    return " ".join(w for w in words if w).strip() or None


class OpenAlexProvider(BaseAcademicProvider):
    """OpenAlex academic works discovery adapter."""

    provider_name = "openalex"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        mailto: str | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.openalex_api_key
        self.mailto = mailto if mailto is not None else settings.openalex_mailto

    def _base_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if self.api_key:
            params["api_key"] = self.api_key
        if self.mailto:
            params["mailto"] = self.mailto
        return params

    @staticmethod
    def _parse_work(work: dict[str, Any]) -> NormalizedPaper | None:
        title = (work.get("display_name") or work.get("title") or "").strip()
        if not title:
            return None

        doi = normalize_doi(work.get("doi"))
        ids = work.get("ids") or {}
        if not doi:
            doi = normalize_doi(ids.get("doi"))

        arxiv_id: str | None = None
        primary_loc = work.get("primary_location") or {}
        landing_url = primary_loc.get("landing_page_url") or work.get("doi")
        pdf_url = primary_loc.get("pdf_url")

        oa_info = work.get("open_access") or {}
        if not pdf_url:
            pdf_url = oa_info.get("oa_url")
            # Only treat oa_url as direct PDF if it looks like a pdf or arxiv pdf
            if pdf_url and "arxiv.org/abs/" in pdf_url:
                arxiv_id = normalize_arxiv_id(pdf_url)
                pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else pdf_url

        if not pdf_url:
            for loc in work.get("locations") or []:
                if loc.get("pdf_url"):
                    pdf_url = loc["pdf_url"]
                    break

        authors = []
        for authorship in work.get("authorships") or []:
            author_obj = authorship.get("author") or {}
            name = (author_obj.get("display_name") or "").strip()
            if name:
                institutions = authorship.get("institutions") or []
                aff = institutions[0].get("display_name") if institutions else None
                authors.append(
                    {
                        "name": name,
                        "affiliation": aff,
                        "openalex_id": author_obj.get("id"),
                    }
                )

        source = primary_loc.get("source") or {}
        venue = source.get("display_name")

        topics = work.get("topics") or work.get("concepts") or []
        keywords = [t.get("display_name") for t in topics[:8] if t.get("display_name")]
        domain = keywords[0] if keywords else None

        abstract = reconstruct_abstract(work.get("abstract_inverted_index"))

        return NormalizedPaper(
            title=title,
            abstract=abstract,
            authors=authors,
            publication_year=work.get("publication_year"),
            publication_date=work.get("publication_date"),
            venue=venue,
            publication_type=work.get("type"),
            research_domain=domain,
            doi=doi,
            arxiv_id=arxiv_id,
            openalex_id=work.get("id"),
            citation_count=work.get("cited_by_count"),
            reference_count=len(work.get("referenced_works") or []),
            is_open_access=bool(oa_info.get("is_oa") or pdf_url),
            pdf_url=pdf_url,
            landing_url=landing_url,
            license_info=primary_loc.get("license"),
            source_providers=["openalex"],
            keywords=keywords,
            raw_metadata={
                "openalex_id": work.get("id"),
                "related_works": (work.get("related_works") or [])[:10],
            },
        )

    async def search(self, query: PaperSearchQuery) -> list[NormalizedPaper]:
        params = self._base_params()
        params["search"] = query.effective_query()
        params["per-page"] = min(max(query.limit, 1), 50)
        page_num = (query.offset // max(query.limit, 1)) + 1
        params["page"] = page_num

        filters = []
        if query.year_from and query.year_to:
            filters.append(f"publication_year:{query.year_from}-{query.year_to}")
        elif query.year_from:
            filters.append(f"from_publication_date:{query.year_from}-01-01")
        elif query.year_to:
            filters.append(f"to_publication_date:{query.year_to}-12-31")
        if query.open_access_only:
            filters.append("is_oa:true")
        if query.publication_type:
            clean_type = re.sub(r"[^a-zA-Z0-9_-]", "", query.publication_type.lower())
            if clean_type:
                filters.append(f"type:{clean_type}")
        if filters:
            params["filter"] = ",".join(filters)

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.get(f"{OPENALEX_BASE_URL}/works", params=params)
        except httpx.HTTPError as exc:
            raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc

        logger.info("openalex_search", status_code=response.status_code)
        if response.status_code != 200:
            raise ExternalProviderError(
                self.provider_name, f"OpenAlex returned status {response.status_code}"
            )

        results = response.json().get("results") or []
        return [p for w in results if (p := self._parse_work(w)) is not None]

    async def get_by_doi(self, doi: str) -> NormalizedPaper | None:
        norm = normalize_doi(doi)
        if not norm:
            return None
        params = self._base_params()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{OPENALEX_BASE_URL}/works/https://doi.org/{norm}",
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ExternalProviderError(
                self.provider_name, f"OpenAlex returned status {response.status_code}"
            )
        return self._parse_work(response.json())

    async def get_related_works(self, openalex_id: str, limit: int = 10) -> list[NormalizedPaper]:
        work_id = openalex_id.rsplit("/", 1)[-1]
        params = self._base_params()
        params["filter"] = f"related_to:{work_id}"
        params["per-page"] = min(limit, 25)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(f"{OPENALEX_BASE_URL}/works", params=params)
            if response.status_code != 200:
                return []
            results = response.json().get("results") or []
            return [p for w in results if (p := self._parse_work(w)) is not None]
        except Exception:
            return []

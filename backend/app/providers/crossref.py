from __future__ import annotations

import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger
from app.database.repositories.paper_repo import normalize_doi
from app.providers.base_provider import BaseAcademicProvider, NormalizedPaper, PaperSearchQuery

logger = get_logger(__name__)

CROSSREF_BASE_URL = "https://api.crossref.org"


def _strip_jats_xml(raw_abstract: str | None) -> str | None:
    if not raw_abstract:
        return None
    cleaned = re.sub(r"<[^>]+>", " ", raw_abstract)
    return re.sub(r"\s+", " ", cleaned).strip() or None


class CrossrefProvider(BaseAcademicProvider):
    """Crossref REST API adapter with polite-pool mailto support."""

    provider_name = "crossref"

    def __init__(self, *, mailto: str | None = None) -> None:
        settings = get_settings()
        self.mailto = mailto if mailto is not None else settings.crossref_mailto

    def _headers(self) -> dict[str, str]:
        ua = "PaperPilotAI/0.1.0"
        if self.mailto:
            ua += f" (mailto:{self.mailto})"
        return {"User-Agent": ua, "Accept": "application/json"}

    @staticmethod
    def _extract_year_and_date(item: dict[str, Any]) -> tuple[int | None, str | None]:
        for field in ("published-print", "published-online", "issued", "created"):
            part = item.get(field) or {}
            date_parts = part.get("date-parts") or []
            if date_parts and date_parts[0]:
                parts = date_parts[0]
                year = int(parts[0]) if len(parts) >= 1 and parts[0] else None
                date_str = "-".join(f"{int(p):02d}" if idx > 0 else str(p) for idx, p in enumerate(parts[:3]))
                return year, date_str
        return None, None

    @classmethod
    def _parse_item(cls, item: dict[str, Any]) -> NormalizedPaper | None:
        titles = item.get("title") or []
        title = (titles[0] if titles else "").strip()
        if not title:
            return None

        doi = normalize_doi(item.get("DOI"))
        year, pub_date = cls._extract_year_and_date(item)
        container = item.get("container-title") or []
        venue = container[0] if container else None

        authors = []
        for a in item.get("author") or []:
            given = (a.get("given") or "").strip()
            family = (a.get("family") or "").strip()
            full_name = f"{given} {family}".strip() or (a.get("name") or "").strip()
            if full_name:
                affs = a.get("affiliation") or []
                aff = affs[0].get("name") if affs and isinstance(affs[0], dict) else None
                authors.append({"name": full_name, "affiliation": aff})

        pdf_url: str | None = None
        for link in item.get("link") or []:
            if link.get("content-type") == "application/pdf" and link.get("URL"):
                pdf_url = link["URL"]
                break

        licenses = item.get("license") or []
        license_url = licenses[0].get("URL") if licenses and isinstance(licenses[0], dict) else None

        return NormalizedPaper(
            title=title,
            abstract=_strip_jats_xml(item.get("abstract")),
            authors=authors,
            publication_year=year,
            publication_date=pub_date,
            venue=venue,
            publication_type=item.get("type"),
            research_domain=(item.get("subject") or [None])[0],
            doi=doi,
            citation_count=item.get("is-referenced-by-count"),
            reference_count=item.get("reference-count"),
            is_open_access=bool(pdf_url),
            pdf_url=pdf_url,
            landing_url=item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
            license_info=license_url,
            source_providers=["crossref"],
            keywords=list(item.get("subject") or [])[:8],
            raw_metadata={"crossref_type": item.get("type")},
        )

    async def search(self, query: PaperSearchQuery) -> list[NormalizedPaper]:
        params: dict[str, Any] = {
            "query": query.effective_query(),
            "rows": min(max(query.limit, 1), 50),
            "offset": max(query.offset, 0),
        }
        if self.mailto:
            params["mailto"] = self.mailto

        filters = []
        if query.year_from:
            filters.append(f"from-pub-date:{query.year_from}-01-01")
        if query.year_to:
            filters.append(f"until-pub-date:{query.year_to}-12-31")
        if query.author:
            params["query.author"] = query.author
        if filters:
            params["filter"] = ",".join(filters)

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.get(
                    f"{CROSSREF_BASE_URL}/works",
                    params=params,
                    headers=self._headers(),
                )
        except httpx.HTTPError as exc:
            raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc

        logger.info("crossref_search", status_code=response.status_code)
        if response.status_code != 200:
            raise ExternalProviderError(
                self.provider_name, f"Crossref returned status {response.status_code}"
            )

        items = (response.json().get("message") or {}).get("items") or []
        return [p for item in items if (p := self._parse_item(item)) is not None]

    async def get_by_doi(self, doi: str) -> NormalizedPaper | None:
        norm = normalize_doi(doi)
        if not norm:
            return None
        params = {"mailto": self.mailto} if self.mailto else {}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{CROSSREF_BASE_URL}/works/{norm}",
                    params=params,
                    headers=self._headers(),
                )
        except httpx.HTTPError as exc:
            raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ExternalProviderError(
                self.provider_name, f"Crossref returned status {response.status_code}"
            )
        msg = response.json().get("message") or {}
        return self._parse_item(msg)

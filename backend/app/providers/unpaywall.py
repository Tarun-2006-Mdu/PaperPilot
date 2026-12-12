from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.repositories.paper_repo import normalize_doi

logger = get_logger(__name__)

UNPAYWALL_BASE_URL = "https://api.unpaywall.org/v2"


@dataclass
class UnpaywallResult:
    doi: str
    is_oa: bool
    pdf_url: str | None = None
    landing_url: str | None = None
    license_info: str | None = None
    host_type: str | None = None


class UnpaywallProvider:
    """
    Unpaywall API v2 DOI-based open-access lookup.
    Identifies legally available repository or publisher open-access PDFs.
    """

    provider_name = "unpaywall"

    def __init__(self, *, email: str | None = None) -> None:
        settings = get_settings()
        self.email = (email if email is not None else settings.unpaywall_email).strip()

    async def lookup_doi(self, doi: str) -> UnpaywallResult | None:
        norm_doi = normalize_doi(doi)
        if not norm_doi or not self.email:
            return None

        url = f"{UNPAYWALL_BASE_URL}/{norm_doi}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url, params={"email": self.email})
        except httpx.HTTPError as exc:
            logger.warning("unpaywall_http_error", error=str(exc))
            return None

        logger.info("unpaywall_lookup", status_code=response.status_code)
        if response.status_code != 200:
            return None

        data = response.json()
        best_loc = data.get("best_oa_location") or {}
        pdf_url = best_loc.get("url_for_pdf")
        if not pdf_url:
            for loc in data.get("oa_locations") or []:
                if loc.get("url_for_pdf"):
                    pdf_url = loc["url_for_pdf"]
                    best_loc = loc
                    break

        return UnpaywallResult(
            doi=norm_doi,
            is_oa=bool(data.get("is_oa")),
            pdf_url=pdf_url,
            landing_url=best_loc.get("url_for_landing_page") or data.get("doi_url"),
            license_info=best_loc.get("license"),
            host_type=best_loc.get("host_type"),
        )

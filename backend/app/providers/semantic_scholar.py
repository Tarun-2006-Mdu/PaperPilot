from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import random
import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger
from app.core.redis_client import get_redis
from app.database.repositories.paper_repo import normalize_arxiv_id, normalize_doi
from app.providers.base_provider import BaseAcademicProvider, NormalizedPaper, PaperSearchQuery
from app.providers.rate_limiter import GlobalRateLimiter, semantic_scholar_rate_limiter

logger = get_logger(__name__)

S2_BASE_URL = "https://api.semanticscholar.org/graph/v1"
S2_PAPER_FIELDS = (
    "paperId,externalIds,title,abstract,year,publicationDate,venue,"
    "publicationTypes,fieldsOfStudy,citationCount,referenceCount,"
    "isOpenAccess,openAccessPdf,authors,url"
)


class SemanticScholarProvider(BaseAcademicProvider):
    """
    Semantic Scholar Graph API v1 adapter.
    Enforces global >=1.25s rate limit across all endpoints via Redis, handles 429 + Retry-After,
    exponential backoff with jitter, caching, and credential-free logging.
    """

    provider_name = "semantic_scholar"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        rate_limiter: GlobalRateLimiter | None = None,
        max_retries: int = 3,
        cache_ttl_seconds: int = 900,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.semantic_scholar_api_key
        self.rate_limiter = rate_limiter or semantic_scholar_rate_limiter
        self.rate_limiter.min_interval_seconds = max(
            settings.semantic_scholar_min_interval_seconds, 1.25
        )
        self.max_retries = max_retries
        self.cache_ttl_seconds = cache_ttl_seconds
        self._in_flight_lock = asyncio.Lock()

    def _build_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        url = f"{S2_BASE_URL}{path}"
        headers = self._build_headers()

        for attempt in range(self.max_retries + 1):
            # Serialize local concurrent attempts and acquire global Redis rate-limit slot
            async with self._in_flight_lock:
                waited = await self.rate_limiter.acquire()
                start = time.monotonic()

                close_client = False
                http_client = client
                if http_client is None:
                    http_client = httpx.AsyncClient(timeout=20.0)
                    close_client = True

                try:
                    response = await http_client.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        headers=headers,
                    )
                except httpx.HTTPError as exc:
                    elapsed = round(time.monotonic() - start, 3)
                    logger.warning(
                        "semantic_scholar_http_error",
                        method=method,
                        path=path,
                        attempt=attempt + 1,
                        elapsed_s=elapsed,
                        error=str(exc),
                    )
                    if attempt >= self.max_retries:
                        raise ExternalProviderError(self.provider_name, f"Request failed: {exc}") from exc
                    backoff = (1.5 * (2**attempt)) + random.uniform(0.1, 0.5)
                    await asyncio.sleep(backoff)
                    continue
                finally:
                    if close_client:
                        await http_client.aclose()

            elapsed = round(time.monotonic() - start, 3)
            logger.info(
                "semantic_scholar_request",
                method=method,
                path=path,
                status_code=response.status_code,
                waited_s=round(waited, 3),
                elapsed_s=elapsed,
                authenticated=bool(self.api_key),
            )

            if response.status_code == 200:
                return response.json()

            if response.status_code == 429:
                retry_after_raw = response.headers.get("Retry-After")
                retry_after: float
                if retry_after_raw:
                    try:
                        retry_after = max(float(retry_after_raw), 1.25)
                    except ValueError:
                        retry_after = 2.0 * (2**attempt)
                else:
                    retry_after = (2.0 * (2**attempt)) + random.uniform(0.2, 0.8)

                await self.rate_limiter.push_back(retry_after)
                if attempt >= self.max_retries:
                    raise ExternalProviderError(
                        self.provider_name,
                        "Semantic Scholar rate limit exceeded (HTTP 429) after retries.",
                        status_code=429,
                    )
                await asyncio.sleep(retry_after)
                continue

            if response.status_code in (401, 403):
                raise ExternalProviderError(
                    self.provider_name,
                    "Semantic Scholar API authentication failed. Verify SEMANTIC_SCHOLAR_API_KEY.",
                    status_code=response.status_code,
                )

            if response.status_code == 404:
                return {}

            if response.status_code >= 500 and attempt < self.max_retries:
                backoff = (1.5 * (2**attempt)) + random.uniform(0.1, 0.5)
                await asyncio.sleep(backoff)
                continue

            raise ExternalProviderError(
                self.provider_name,
                f"Semantic Scholar returned status {response.status_code}",
                status_code=502,
            )

        raise ExternalProviderError(self.provider_name, "Exceeded retry budget")

    async def _get_cached(self, cache_key: str) -> Any | None:
        redis = await get_redis()
        if redis is None:
            return None
        try:
            raw = await redis.get(cache_key)
            return json.loads(raw) if raw else None
        except Exception:
            return None

    async def _set_cached(self, cache_key: str, value: Any) -> None:
        redis = await get_redis()
        if redis is None:
            return
        with contextlib.suppress(Exception):
            await redis.set(cache_key, json.dumps(value), ex=self.cache_ttl_seconds)

    @staticmethod
    def _parse_paper(raw: dict[str, Any]) -> NormalizedPaper | None:
        title = (raw.get("title") or "").strip()
        if not title:
            return None

        ext_ids = raw.get("externalIds") or {}
        doi = normalize_doi(ext_ids.get("DOI"))
        arxiv_id = normalize_arxiv_id(ext_ids.get("ArXiv"))
        oa_pdf = raw.get("openAccessPdf") or {}
        pdf_url = oa_pdf.get("url")
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

        authors = [
            {
                "name": a.get("name", "").strip(),
                "semantic_scholar_id": a.get("authorId"),
            }
            for a in (raw.get("authors") or [])
            if a.get("name")
        ]

        fields_of_study = raw.get("fieldsOfStudy") or []
        pub_types = raw.get("publicationTypes") or []

        return NormalizedPaper(
            title=title,
            abstract=raw.get("abstract"),
            authors=authors,
            publication_year=raw.get("year"),
            publication_date=raw.get("publicationDate"),
            venue=raw.get("venue") or None,
            publication_type=pub_types[0] if pub_types else None,
            research_domain=fields_of_study[0] if fields_of_study else None,
            doi=doi,
            arxiv_id=arxiv_id,
            semantic_scholar_id=raw.get("paperId"),
            citation_count=raw.get("citationCount"),
            reference_count=raw.get("referenceCount"),
            is_open_access=bool(raw.get("isOpenAccess") or pdf_url),
            pdf_url=pdf_url,
            landing_url=raw.get("url"),
            license_info=oa_pdf.get("license"),
            source_providers=["semantic_scholar"],
            keywords=list(fields_of_study),
            raw_metadata={"semantic_scholar_id": raw.get("paperId")},
        )

    async def search(self, query: PaperSearchQuery) -> list[NormalizedPaper]:
        eff_query = query.effective_query()
        params: dict[str, Any] = {
            "query": eff_query,
            "limit": min(max(query.limit, 1), 50),
            "offset": max(query.offset, 0),
            "fields": S2_PAPER_FIELDS,
        }
        if query.year_from or query.year_to:
            start_y = query.year_from or 1900
            end_y = query.year_to or 2100
            params["year"] = f"{start_y}-{end_y}"
        if query.venue:
            params["venue"] = query.venue
        if query.open_access_only:
            params["openAccessPdf"] = ""

        cache_digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
        cache_key = f"cache:s2:search:{cache_digest}"
        cached = await self._get_cached(cache_key)
        if cached is not None:
            return [p for item in cached if (p := self._parse_paper(item)) is not None]

        data = await self._request("GET", "/paper/search", params=params)
        raw_items = data.get("data") or []
        await self._set_cached(cache_key, raw_items)
        return [p for item in raw_items if (p := self._parse_paper(item)) is not None]

    async def batch_get_papers(self, paper_ids: list[str]) -> list[NormalizedPaper]:
        """Batch fetch papers using POST /paper/batch to conserve API quota."""
        if not paper_ids:
            return []
        clean_ids = [pid.strip() for pid in paper_ids if pid and pid.strip()][:100]
        if not clean_ids:
            return []

        cache_digest = hashlib.sha256(json.dumps(clean_ids).encode()).hexdigest()
        cache_key = f"cache:s2:batch:{cache_digest}"
        cached = await self._get_cached(cache_key)
        if cached is not None:
            return [p for item in cached if item and (p := self._parse_paper(item)) is not None]

        data = await self._request(
            "POST",
            "/paper/batch",
            params={"fields": S2_PAPER_FIELDS},
            json_body={"ids": clean_ids},
        )
        items: list[dict[str, Any]] = data if isinstance(data, list) else []
        await self._set_cached(cache_key, items)
        return [p for item in items if item and (p := self._parse_paper(item)) is not None]

    async def get_by_doi(self, doi: str) -> NormalizedPaper | None:
        norm = normalize_doi(doi)
        if not norm:
            return None
        cache_key = f"cache:s2:doi:{norm}"
        cached = await self._get_cached(cache_key)
        if cached is not None:
            return self._parse_paper(cached)

        data = await self._request(
            "GET",
            f"/paper/DOI:{norm}",
            params={"fields": S2_PAPER_FIELDS},
        )
        if not data:
            return None
        await self._set_cached(cache_key, data)
        return self._parse_paper(data)

    async def get_recommendations(self, paper_id: str, limit: int = 10) -> list[NormalizedPaper]:
        """Fetch recommendations from Semantic Scholar Recommendations API via graph/recommendations."""
        url = f"https://api.semanticscholar.org/recommendations/v1/papers/forpaper/{paper_id}"
        headers = self._build_headers()
        async with self._in_flight_lock:
            await self.rate_limiter.acquire()
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.get(
                    url,
                    params={"fields": S2_PAPER_FIELDS, "limit": min(limit, 25)},
                    headers=headers,
                )
        logger.info(
            "semantic_scholar_recommendations_request",
            status_code=response.status_code,
            authenticated=bool(self.api_key),
        )
        if response.status_code == 200:
            recs = response.json().get("recommendedPapers") or []
            return [p for item in recs if (p := self._parse_paper(item)) is not None]
        return []

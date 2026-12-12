from __future__ import annotations

import asyncio
import time

import httpx
import pytest
import respx
from app.providers.arxiv import ArxivProvider
from app.providers.base_provider import NormalizedPaper, PaperSearchQuery
from app.providers.crossref import CrossrefProvider
from app.providers.openalex import OpenAlexProvider, reconstruct_abstract
from app.providers.provider_manager import ProviderManager
from app.providers.rate_limiter import GlobalRateLimiter
from app.providers.semantic_scholar import SemanticScholarProvider
from app.providers.unpaywall import UnpaywallProvider


@pytest.mark.asyncio
async def test_semantic_scholar_global_rate_limiter_enforces_interval():
    # Use in-process monotonic path (no fakeredis TIME lua dependency) and verify >= 1.25s spacing
    limiter = GlobalRateLimiter("s2_test", min_interval_seconds=1.25)
    t0 = time.monotonic()
    await limiter.acquire(redis_client=None)
    await limiter.acquire(redis_client=None)
    elapsed = time.monotonic() - t0
    assert elapsed >= 1.20


@pytest.mark.asyncio
async def test_semantic_scholar_concurrent_calls_do_not_bypass_limiter():
    limiter = GlobalRateLimiter("s2_concurrent", min_interval_seconds=1.25)
    timestamps: list[float] = []

    async def worker():
        await limiter.acquire(redis_client=None)
        timestamps.append(time.monotonic())

    await asyncio.gather(worker(), worker())
    assert len(timestamps) == 2
    assert abs(timestamps[1] - timestamps[0]) >= 1.20


@pytest.mark.asyncio
@respx.mock
async def test_semantic_scholar_handles_429_and_uses_api_key_header(fake_redis):
    limiter = GlobalRateLimiter("s2_429_test", min_interval_seconds=1.25)
    provider = SemanticScholarProvider(api_key="dummy-test-key", rate_limiter=limiter, max_retries=1)

    route = respx.get("https://api.semanticscholar.org/graph/v1/paper/search").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "1.25"}),
            httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "paperId": "s2-abc",
                            "title": "Attention Is All You Need",
                            "abstract": "Transformer sequence transduction model.",
                            "year": 2017,
                            "citationCount": 90000,
                            "isOpenAccess": True,
                            "externalIds": {"DOI": "10.5555/3295222.3295349", "ArXiv": "1706.03762"},
                            "openAccessPdf": {"url": "https://arxiv.org/pdf/1706.03762.pdf"},
                            "authors": [{"authorId": "a1", "name": "Ashish Vaswani"}],
                        }
                    ]
                },
            ),
        ]
    )

    papers = await provider.search(PaperSearchQuery(query="attention transformer", limit=5))
    assert route.called
    assert route.calls[0].request.headers["x-api-key"] == "dummy-test-key"
    assert len(papers) == 1
    assert papers[0].doi == "10.5555/3295222.3295349"
    assert papers[0].arxiv_id == "1706.03762"


@pytest.mark.asyncio
@respx.mock
async def test_openalex_arxiv_crossref_unpaywall_adapters():
    # OpenAlex inverted abstract reconstruction
    assert reconstruct_abstract({"Retrieval": [0], "augmented": [1], "generation": [2]}) == "Retrieval augmented generation"

    respx.get("https://api.openalex.org/works").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W123",
                        "display_name": "OpenAlex Paper",
                        "publication_year": 2024,
                        "doi": "https://doi.org/10.1000/oa1",
                        "cited_by_count": 42,
                        "abstract_inverted_index": {"Open": [0], "research": [1]},
                        "open_access": {"is_oa": True, "oa_url": "https://example.org/oa.pdf"},
                        "primary_location": {"source": {"display_name": "ICLR"}},
                        "authorships": [{"author": {"display_name": "Jane Doe"}, "institutions": []}],
                    }
                ]
            },
        )
    )
    oa_papers = await OpenAlexProvider().search(PaperSearchQuery(query="open research"))
    assert len(oa_papers) == 1
    assert oa_papers[0].abstract == "Open research"
    assert oa_papers[0].doi == "10.1000/oa1"

    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2401.00001v1</id>
        <published>2024-01-05T00:00:00Z</published>
        <title>Graph RAG Survey</title>
        <summary>Survey of graph retrieval.</summary>
        <author><name>John Smith</name></author>
        <category term="cs.CL"/>
        <link title="pdf" href="https://arxiv.org/pdf/2401.00001v1.pdf" type="application/pdf"/>
      </entry>
    </feed>"""
    respx.get("https://export.arxiv.org/api/query").mock(return_value=httpx.Response(200, text=arxiv_xml))
    ax_papers = await ArxivProvider().search(PaperSearchQuery(query="graph rag"))
    assert len(ax_papers) == 1
    assert ax_papers[0].arxiv_id == "2401.00001"
    assert ax_papers[0].is_open_access is True

    respx.get("https://api.crossref.org/works").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "items": [
                        {
                            "DOI": "10.1000/cr1",
                            "title": ["Crossref Evaluation"],
                            "container-title": ["Nature Machine Intelligence"],
                            "published-print": {"date-parts": [[2023, 5, 1]]},
                            "author": [{"given": "Ada", "family": "Lovelace"}],
                            "is-referenced-by-count": 15,
                        }
                    ]
                }
            },
        )
    )
    cr_papers = await CrossrefProvider(mailto="test@example.com").search(PaperSearchQuery(query="evaluation"))
    assert len(cr_papers) == 1
    assert cr_papers[0].venue == "Nature Machine Intelligence"

    respx.get("https://api.unpaywall.org/v2/10.1000/oa1").mock(
        return_value=httpx.Response(
            200,
            json={
                "is_oa": True,
                "best_oa_location": {"url_for_pdf": "https://repo.edu/paper.pdf", "license": "cc-by"},
            },
        )
    )
    uw = await UnpaywallProvider(email="test@example.com").lookup_doi("10.1000/oa1")
    assert uw is not None
    assert uw.pdf_url == "https://repo.edu/paper.pdf"


def test_provider_manager_strict_deduplication_priority():
    p1 = NormalizedPaper(
        title="Neural Information Retrieval",
        publication_year=2023,
        doi="10.1000/xyz",
        source_providers=["openalex"],
    )
    p2 = NormalizedPaper(
        title="Neural Information Retrieval (Preprint)",
        publication_year=2023,
        doi="https://doi.org/10.1000/XYZ",
        citation_count=20,
        source_providers=["crossref"],
    )
    # Different year + no matching IDs => must NOT merge solely on title similarity
    p3 = NormalizedPaper(
        title="Neural Information Retrieval",
        publication_year=2021,
        source_providers=["arxiv"],
    )

    deduped = ProviderManager.deduplicate([p1, p2, p3])
    assert len(deduped) == 2
    assert sorted(deduped[0].source_providers) == ["crossref", "openalex"]
    assert deduped[0].citation_count == 20

from __future__ import annotations

import os

import pytest
from app.providers.arxiv import ArxivProvider
from app.providers.base_provider import PaperSearchQuery
from app.providers.openalex import OpenAlexProvider
from app.providers.semantic_scholar import SemanticScholarProvider


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_openalex_and_arxiv_discovery():
    oa = OpenAlexProvider()
    oa_res = await oa.search(PaperSearchQuery(query="retrieval augmented generation", limit=2))
    assert len(oa_res) >= 1

    ax = ArxivProvider()
    ax_res = await ax.search(PaperSearchQuery(query="transformer attention", limit=2))
    assert len(ax_res) >= 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_semantic_scholar_with_env_key():
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    if not key:
        pytest.skip("SEMANTIC_SCHOLAR_API_KEY not set")
    s2 = SemanticScholarProvider(api_key=key)
    res = await s2.search(PaperSearchQuery(query="attention is all you need", limit=2))
    assert len(res) >= 1

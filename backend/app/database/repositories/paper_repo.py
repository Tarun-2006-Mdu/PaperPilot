from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Author, Paper, PaperAuthor


def normalize_title(title: str) -> str:
    """Normalize a paper title for strict deduplication comparisons."""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", title.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    cleaned = doi.strip().lower()
    cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", cleaned)
    return cleaned or None


def normalize_arxiv_id(arxiv_id: str | None) -> str | None:
    if not arxiv_id:
        return None
    cleaned = arxiv_id.strip()
    cleaned = re.sub(r"^https?://arxiv\.org/(abs|pdf)/", "", cleaned)
    cleaned = re.sub(r"\.pdf$", "", cleaned)
    cleaned = re.sub(r"v\d+$", "", cleaned)
    return cleaned or None


class PaperRepository:
    """Database operations for papers and authors with deterministic deduplication."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_existing(
        self,
        *,
        doi: str | None = None,
        arxiv_id: str | None = None,
        semantic_scholar_id: str | None = None,
        title: str | None = None,
        publication_year: int | None = None,
    ) -> Paper | None:
        norm_doi = normalize_doi(doi)
        norm_arxiv = normalize_arxiv_id(arxiv_id)

        if norm_doi:
            res = await self.session.execute(select(Paper).where(Paper.doi == norm_doi))
            if found := res.scalar_one_or_none():
                return found

        if norm_arxiv:
            res = await self.session.execute(select(Paper).where(Paper.arxiv_id == norm_arxiv))
            if found := res.scalar_one_or_none():
                return found

        if semantic_scholar_id:
            res = await self.session.execute(
                select(Paper).where(Paper.semantic_scholar_id == semantic_scholar_id)
            )
            if found := res.scalar_one_or_none():
                return found

        if title and publication_year is not None:
            norm_t = normalize_title(title)
            res = await self.session.execute(
                select(Paper).where(
                    Paper.normalized_title == norm_t,
                    Paper.publication_year == publication_year,
                )
            )
            if found := res.scalar_one_or_none():
                return found

        return None

    async def upsert_paper(self, data: dict[str, Any]) -> Paper:
        norm_doi = normalize_doi(data.get("doi"))
        norm_arxiv = normalize_arxiv_id(data.get("arxiv_id"))
        s2_id = data.get("semantic_scholar_id")
        title = data["title"]
        year = data.get("publication_year")

        existing = await self.find_existing(
            doi=norm_doi,
            arxiv_id=norm_arxiv,
            semantic_scholar_id=s2_id,
            title=title,
            publication_year=year,
        )

        if existing:
            # Merge non-null metadata without overwriting existing richer fields
            if not existing.abstract and data.get("abstract"):
                existing.abstract = data["abstract"]
            if not existing.doi and norm_doi:
                existing.doi = norm_doi
            if not existing.arxiv_id and norm_arxiv:
                existing.arxiv_id = norm_arxiv
            if not existing.semantic_scholar_id and s2_id:
                existing.semantic_scholar_id = s2_id
            if not existing.openalex_id and data.get("openalex_id"):
                existing.openalex_id = data["openalex_id"]
            if not existing.venue and data.get("venue"):
                existing.venue = data["venue"]
            if not existing.pdf_url and data.get("pdf_url"):
                existing.pdf_url = data["pdf_url"]
            if not existing.landing_url and data.get("landing_url"):
                existing.landing_url = data["landing_url"]
            if not existing.license_info and data.get("license_info"):
                existing.license_info = data["license_info"]
            if data.get("is_open_access"):
                existing.is_open_access = True
            if (
                data.get("citation_count") is not None
                and (existing.citation_count is None or data["citation_count"] > existing.citation_count)
            ):
                existing.citation_count = data["citation_count"]
            if not existing.authors_json and data.get("authors"):
                existing.authors_json = data["authors"]
            providers = set(existing.source_providers or [])
            providers.update(data.get("source_providers", []))
            existing.source_providers = sorted(providers)
            await self.session.flush()
            return existing

        paper = Paper(
            title=title,
            normalized_title=normalize_title(title),
            abstract=data.get("abstract"),
            publication_year=year,
            publication_date=data.get("publication_date"),
            venue=data.get("venue"),
            publication_type=data.get("publication_type"),
            research_domain=data.get("research_domain"),
            doi=norm_doi,
            arxiv_id=norm_arxiv,
            semantic_scholar_id=s2_id,
            openalex_id=data.get("openalex_id"),
            citation_count=data.get("citation_count"),
            reference_count=data.get("reference_count"),
            is_open_access=bool(data.get("is_open_access", False)),
            pdf_url=data.get("pdf_url"),
            landing_url=data.get("landing_url"),
            license_info=data.get("license_info"),
            source_providers=sorted(set(data.get("source_providers", []))),
            authors_json=data.get("authors", []),
            keywords=data.get("keywords", []),
            raw_metadata=data.get("raw_metadata", {}),
        )
        self.session.add(paper)
        await self.session.flush()

        for idx, author_item in enumerate(data.get("authors", [])[:30]):
            name = author_item.get("name") if isinstance(author_item, dict) else str(author_item)
            if not name:
                continue
            author_res = await self.session.execute(select(Author).where(Author.name == name).limit(1))
            author = author_res.scalar_one_or_none()
            if not author:
                author = Author(
                    name=name,
                    semantic_scholar_id=author_item.get("semantic_scholar_id")
                    if isinstance(author_item, dict)
                    else None,
                    openalex_id=author_item.get("openalex_id")
                    if isinstance(author_item, dict)
                    else None,
                )
                self.session.add(author)
                await self.session.flush()
            self.session.add(PaperAuthor(paper_id=paper.id, author_id=author.id, author_order=idx))

        await self.session.flush()
        return paper

    async def get_by_id(self, paper_id: str) -> Paper | None:
        res = await self.session.execute(select(Paper).where(Paper.id == paper_id))
        return res.scalar_one_or_none()

    async def list_papers(
        self,
        *,
        query: str | None = None,
        year: int | None = None,
        open_access_only: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Paper], int]:
        stmt = select(Paper)
        count_stmt = select(func.count(Paper.id))

        filters = []
        if query:
            pattern = f"%{query.strip()}%"
            filters.append(or_(Paper.title.ilike(pattern), Paper.abstract.ilike(pattern)))
        if year is not None:
            filters.append(Paper.publication_year == year)
        if open_access_only:
            filters.append(Paper.is_open_access.is_(True))

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = (await self.session.execute(count_stmt)).scalar_one()
        items = (
            await self.session.execute(
                stmt.order_by(Paper.created_at.desc()).offset(offset).limit(limit)
            )
        ).scalars().all()
        return list(items), int(total)

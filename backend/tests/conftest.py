from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import fakeredis.aioredis
import fitz
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Ensure isolated test environment before importing app modules
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-automated-tests-64-chars-long-xxxxxxxxxx")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("DATABASE_URL_SYNC", "sqlite:///:memory:")

from app.core.config import get_settings  # noqa: E402
from app.core.redis_client import set_redis_client  # noqa: E402
from app.database.database import Base, configure_database, get_engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    storage = tmp_path / "storage"
    pdfs = storage / "pdfs"
    reports = storage / "reports"
    pdfs.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_dir", str(storage))
    monkeypatch.setattr(settings, "pdf_storage_dir", str(pdfs))
    monkeypatch.setattr(settings, "report_storage_dir", str(reports))
    return tmp_path


@pytest_asyncio.fixture
async def fake_redis():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    set_redis_client(client)
    yield client
    await client.aclose()
    set_redis_client(None)


@pytest_asyncio.fixture
async def async_client(tmp_path: Path, fake_redis) -> AsyncGenerator[AsyncClient, None]:
    db_file = tmp_path / "test.db"
    configure_database(f"sqlite+aiosqlite:///{db_file}")
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def make_sample_pdf_bytes(
    title: str = "Sample Research Paper",
    body_sections: dict[str, str] | None = None,
) -> bytes:
    """Create a genuine valid PDF in memory using PyMuPDF for deterministic testing."""
    sections = body_sections or {
        "Abstract": (
            "We propose PilotNet, a retrieval-augmented Transformer model for scientific literature synthesis. "
            "On MS MARCO and HotpotQA, PilotNet achieves 88.4% accuracy and 0.86 F1-score."
        ),
        "1. Introduction": (
            "Our objective is to reduce hallucination in automated paper analysis. "
            "Existing methods struggle with multi-page provenance tracking."
        ),
        "2. Methodology": (
            "We combine PyMuPDF section extraction, BM25 lexical scoring, and Qdrant dense embeddings "
            "using AdamW optimization."
        ),
        "3. Results and Limitations": (
            "PilotNet outperforms baseline RAG by 6.2% accuracy. "
            "A key limitation is sensitivity to scanned OCR noise."
        ),
        "4. Conclusion": (
            "Future work will explore multilingual scientific corpora."
        ),
    }

    doc = fitz.open()
    page = doc.new_page()
    y = 60
    page.insert_text((50, y), title, fontsize=14)
    y += 30
    for heading, text in sections.items():
        if y > 700:
            page = doc.new_page()
            y = 60
        page.insert_text((50, y), heading, fontsize=12)
        y += 18
        for idx in range(0, len(text), 85):
            if y > 740:
                page = doc.new_page()
                y = 60
            page.insert_text((50, y), text[idx : idx + 85], fontsize=10)
            y += 14
        y += 12

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes

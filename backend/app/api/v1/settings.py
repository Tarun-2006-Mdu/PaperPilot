from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.redis_client import check_redis_health
from app.database.database import check_database_health, get_db
from app.database.models import ProviderConfig, User
from app.rag.vector_store import QdrantVectorStore
from app.schemas.rag import ProviderStatusItem, ProviderTestRequest
from app.services.llm_provider import LlmProviderManager

router = APIRouter(prefix="/settings", tags=["Settings & Provider Status"])


@router.get("/providers", response_model=list[ProviderStatusItem])
async def get_provider_statuses(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ProviderStatusItem]:
    """Return configured providers and infrastructure statuses WITHOUT exposing any secrets."""
    settings = get_settings()
    stored_configs = {
        c.provider_name: c
        for c in (await db.execute(select(ProviderConfig))).scalars().all()
    }

    def _is_enabled(name: str, default: bool = True) -> bool:
        cfg = stored_configs.get(name)
        return cfg.is_enabled if cfg is not None else default

    llm_meta = LlmProviderManager().get_active_metadata()
    db_ok, db_msg = await check_database_health()
    redis_ok, redis_msg = await check_redis_health()
    qdrant_ok, qdrant_msg = QdrantVectorStore().check_health()

    return [
        ProviderStatusItem(
            name="semantic_scholar",
            provider_type="academic",
            configured=bool(settings.semantic_scholar_api_key.strip()),
            enabled=_is_enabled("semantic_scholar", True),
            details={
                "min_interval_seconds": settings.semantic_scholar_min_interval_seconds,
                "rate_limit_enforced": "1 req/s global Redis limiter",
            },
        ),
        ProviderStatusItem(
            name="openalex",
            provider_type="academic",
            configured=True,
            enabled=_is_enabled("openalex", True),
            details={"api_key_present": bool(settings.openalex_api_key.strip())},
        ),
        ProviderStatusItem(
            name="arxiv",
            provider_type="academic",
            configured=True,
            enabled=_is_enabled("arxiv", True),
            details={"access": "public Atom API"},
        ),
        ProviderStatusItem(
            name="crossref",
            provider_type="academic",
            configured=True,
            enabled=_is_enabled("crossref", True),
            details={"polite_pool_configured": bool(settings.crossref_mailto.strip())},
        ),
        ProviderStatusItem(
            name="unpaywall",
            provider_type="academic",
            configured=bool(settings.unpaywall_email.strip()),
            enabled=_is_enabled("unpaywall", True),
            details={"email_configured": bool(settings.unpaywall_email.strip())},
        ),
        ProviderStatusItem(
            name=f"llm:{llm_meta.provider}",
            provider_type="llm",
            configured=llm_meta.configured,
            enabled=True,
            details={"active_provider": llm_meta.provider, "model": llm_meta.model},
        ),
        ProviderStatusItem(
            name="qdrant",
            provider_type="vector",
            configured=qdrant_ok,
            enabled=True,
            details={"status": qdrant_msg, "collection": settings.qdrant_collection},
        ),
        ProviderStatusItem(
            name="postgresql",
            provider_type="database",
            configured=db_ok,
            enabled=True,
            details={"status": db_msg},
        ),
        ProviderStatusItem(
            name="redis",
            provider_type="cache",
            configured=redis_ok,
            enabled=True,
            details={"status": redis_msg},
        ),
    ]


@router.post("/providers/test")
async def test_or_toggle_provider(
    payload: ProviderTestRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    name = payload.provider_name.strip().lower()

    if payload.toggle_enabled is not None and name in {
        "semantic_scholar",
        "openalex",
        "arxiv",
        "crossref",
        "unpaywall",
    }:
        cfg = (
            await db.execute(select(ProviderConfig).where(ProviderConfig.provider_name == name))
        ).scalar_one_or_none()
        if cfg is None:
            cfg = ProviderConfig(
                provider_name=name,
                provider_type="academic",
                is_enabled=payload.toggle_enabled,
            )
            db.add(cfg)
        else:
            cfg.is_enabled = payload.toggle_enabled
        await db.commit()

    if name == "postgresql":
        ok, msg = await check_database_health()
        return {"provider": name, "ok": ok, "message": msg}
    if name == "redis":
        ok, msg = await check_redis_health()
        return {"provider": name, "ok": ok, "message": msg}
    if name == "qdrant":
        ok, msg = QdrantVectorStore().check_health()
        return {"provider": name, "ok": ok, "message": msg}
    if name.startswith("llm"):
        return await LlmProviderManager().test_connection()
    if name == "openalex":
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get("https://api.openalex.org/works", params={"per-page": 1})
            return {"provider": name, "ok": r.status_code == 200, "message": f"HTTP {r.status_code}"}
        except Exception as exc:
            return {"provider": name, "ok": False, "message": str(exc)}
    if name == "arxiv":
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get("https://export.arxiv.org/api/query", params={"search_query": "all:llm", "max_results": 1})
            return {"provider": name, "ok": r.status_code == 200, "message": f"HTTP {r.status_code}"}
        except Exception as exc:
            return {"provider": name, "ok": False, "message": str(exc)}
    if name == "crossref":
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get("https://api.crossref.org/works", params={"rows": 1})
            return {"provider": name, "ok": r.status_code == 200, "message": f"HTTP {r.status_code}"}
        except Exception as exc:
            return {"provider": name, "ok": False, "message": str(exc)}
    if name == "semantic_scholar":
        settings = get_settings()
        return {
            "provider": name,
            "ok": bool(settings.semantic_scholar_api_key.strip()),
            "message": (
                "API key configured (skipping live call to preserve 1 req/s quota)."
                if settings.semantic_scholar_api_key.strip()
                else "SEMANTIC_SCHOLAR_API_KEY not configured."
            ),
        }

    return {"provider": name, "ok": True, "message": "Configuration updated."}

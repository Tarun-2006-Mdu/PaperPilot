from __future__ import annotations

import pytest
from app.core.security import hash_password, verify_password
from httpx import AsyncClient


def test_argon2id_password_hashing():
    raw = "S3cureAcademicPass!"
    hashed = hash_password(raw)
    assert hashed.startswith("$argon2id$")
    assert verify_password(raw, hashed) is True
    assert verify_password("wrong-password", hashed) is False


@pytest.mark.asyncio
async def test_health_and_readiness(async_client: AsyncClient):
    res_health = await async_client.get("/health")
    assert res_health.status_code == 200
    assert res_health.json()["status"] == "healthy"
    assert res_health.headers["X-Content-Type-Options"] == "nosniff"
    assert res_health.headers["X-Frame-Options"] == "DENY"

    res_ready = await async_client.get("/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["dependencies"]["postgresql"]["ok"] is True


@pytest.mark.asyncio
async def test_auth_register_login_me_and_protected_route(async_client: AsyncClient):
    unauth = await async_client.get("/api/v1/auth/me")
    assert unauth.status_code == 401

    reg = await async_client.post(
        "/api/v1/auth/register",
        json={
            "email": "ada@example.com",
            "full_name": "Ada Lovelace",
            "password": "StrongPassword123!",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    assert reg.json()["user"]["email"] == "ada@example.com"

    me = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me.status_code == 200
    assert me.json()["full_name"] == "Ada Lovelace"

    login = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    bad_login = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

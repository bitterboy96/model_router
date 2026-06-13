import os
import sys

import httpx
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RELAY_BACKEND", "mock")
    monkeypatch.setenv("RELAY_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("RELAY_ADMIN_KEY", "testadmin")
    monkeypatch.setenv("RELAY_MODELS", "gpt-5-codex,o4-mini")
    monkeypatch.setenv("RELAY_DEFAULT_MODEL", "gpt-5-codex")

    from model_router.config import get_settings
    get_settings.cache_clear()
    from model_router.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as c:
            yield c


@pytest_asyncio.fixture
async def token(client):
    r = await client.post(
        "/admin/tokens",
        headers={"X-Admin-Key": "testadmin"},
        json={"name": "test", "quota": 0},
    )
    assert r.status_code == 200
    return r.json()["key"]

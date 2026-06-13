import json

import pytest

pytestmark = pytest.mark.asyncio

ADMIN = {"X-Admin-Key": "testadmin"}


async def test_models_requires_auth(client):
    r = await client.get("/v1/models")
    assert r.status_code == 401


async def test_admin_requires_key(client):
    r = await client.get("/admin/tokens")
    assert r.status_code == 401
    r = await client.get("/admin/tokens", headers={"X-Admin-Key": "wrong"})
    assert r.status_code == 401


async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["backend"] == "mock"


async def test_models_with_token(client, token):
    r = await client.get("/v1/models", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    ids = [m["id"] for m in r.json()["data"]]
    assert "gpt-5-codex" in ids and "o4-mini" in ids


async def test_chat_non_stream(client, token):
    r = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"messages": [{"role": "user", "content": "hello world"}]},
    )
    assert r.status_code == 200
    body = r.json()
    content = body["choices"][0]["message"]["content"]
    assert "codex-mock" in content
    assert "hello world" in content
    assert body["usage"]["total_tokens"] > 0
    assert body["session_id"]


async def test_chat_stream(client, token):
    content = ""
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json={"messages": [{"role": "user", "content": "streaming please"}], "stream": True},
    ) as r:
        assert r.status_code == 200
        async for line in r.aiter_lines():
            if line.startswith("data:") and "[DONE]" not in line:
                ev = json.loads(line[5:].strip())
                content += ev["choices"][0]["delta"].get("content", "")
    assert "streaming please" in content


async def test_conversation_resume(client, token):
    h = {"Authorization": f"Bearer {token}"}
    r1 = await client.post(
        "/v1/chat/completions",
        headers=h,
        json={"conversation_id": "conv-x", "messages": [{"role": "user", "content": "turn one"}]},
    )
    s1 = r1.json()["session_id"]
    assert "turn=1" in r1.json()["choices"][0]["message"]["content"]

    r2 = await client.post(
        "/v1/chat/completions",
        headers=h,
        json={"conversation_id": "conv-x", "messages": [{"role": "user", "content": "turn two"}]},
    )
    s2 = r2.json()["session_id"]
    c2 = r2.json()["choices"][0]["message"]["content"]
    assert s1 == s2          # same codex session reused
    assert "turn=2" in c2    # context carried -> second turn
    assert "turn two" in c2


async def test_disabled_token_rejected(client, token):
    # find token id
    toks = (await client.get("/admin/tokens", headers=ADMIN)).json()
    tid = toks[0]["id"]
    await client.patch(f"/admin/tokens/{tid}", headers=ADMIN, json={"enabled": False})
    r = await client.get("/v1/models", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_quota_enforced(client):
    t = (await client.post("/admin/tokens", headers=ADMIN, json={"name": "q", "quota": 1})).json()
    key = t["key"]
    h = {"Authorization": f"Bearer {key}"}
    r1 = await client.post("/v1/chat/completions", headers=h,
                           json={"messages": [{"role": "user", "content": "one"}]})
    assert r1.status_code == 200
    r2 = await client.post("/v1/chat/completions", headers=h,
                           json={"messages": [{"role": "user", "content": "two"}]})
    assert r2.status_code == 429


async def test_logs_recorded(client, token):
    h = {"Authorization": f"Bearer {token}"}
    await client.post("/v1/chat/completions", headers=h,
                      json={"messages": [{"role": "user", "content": "log me"}]})
    logs = (await client.get("/admin/logs", headers=ADMIN)).json()
    assert len(logs) >= 1
    assert logs[0]["status"] == "ok"

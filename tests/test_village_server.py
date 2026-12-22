"""마을 → 봇 대화 입구 (core/village_server.py)"""
import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from config import settings
from core import village_server


@pytest.fixture
def calls(monkeypatch):
    seen = {"query": [], "log": []}

    async def fake_query(key, text, **kw):
        seen["query"].append((key, text, kw))
        if text == "터져":
            raise RuntimeError("비밀 경로")
        return "안녕하세요"

    monkeypatch.setattr(settings, "VILLAGE_CHAT_TOKEN", "tok")
    monkeypatch.setattr(village_server, "a_query", fake_query)
    monkeypatch.setattr(village_server, "log_message", lambda *a, **k: seen["log"].append((a, k)))
    return seen


def post(body, token="tok"):
    async def run():
        async with TestClient(TestServer(village_server.build_app())) as c:
            r = await c.post("/chat", json=body, headers={"X-Village-Token": token})
            return r.status, await r.json()
    return asyncio.run(run())


def test_home_chat(calls):
    assert post({"text": " 안녕 ", "guest": False}) == (200, {"ok": True, "reply": "안녕하세요"})
    key, text, kw = calls["query"][0]
    assert (key, text) == (village_server.CONVERSATION_KEY, "안녕")
    assert kw == {"caller_is_admin": False, "basic_tools_only": False}
    assert [k["direction"] for _, k in calls["log"]] == ["in", "out"]


@pytest.mark.parametrize("body", [{"text": "안녕"}, {"text": "안녕", "guest": True}, {"text": "안녕", "guest": 0}])
def test_guest_is_default_and_limited(calls, body):
    assert post(body)[0] == 200
    key, _, kw = calls["query"][0]
    assert key == village_server.GUEST_KEY
    assert kw == {"caller_is_admin": False, "basic_tools_only": True}


def test_rejects(calls, monkeypatch):
    assert post({"text": "안녕"}, token="bad")[0] == 403
    assert post({"text": "  "})[0] == 400
    assert post(["x"])[0] == 400
    monkeypatch.setattr(settings, "VILLAGE_CHAT_TOKEN", "")
    assert post({"text": "안녕"}, token="")[0] == 403
    assert not calls["query"]


def test_error_hides_detail(calls):
    status, body = post({"text": "터져", "guest": False})
    assert status == 200 and body["ok"] is False and "비밀" not in body["error"]
    assert not calls["log"]


def test_start_off_without_token(monkeypatch):
    monkeypatch.setattr(settings, "VILLAGE_CHAT_TOKEN", "")
    assert asyncio.run(village_server.start()) is False

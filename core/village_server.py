"""
마을(proxmox-village)의 '디스코드봇' 주민에게 건 말을 받아 아메하나가 답하는 작은 HTTP 입구.

  POST /chat   헤더 X-Village-Token, 본문 {"text": "...", "guest": false}  →  {"ok": true, "reply": "..."}

- settings.VILLAGE_CHAT_TOKEN 이 비어 있으면 열지 않는다. 기본은 127.0.0.1 에만 연다(마을과 같은 컨테이너).
- 마을 화면에서는 누가 말하는지 확인할 수 없으므로 항상 일반 사용자 권한으로 답한다
  (caller_is_admin=False - 서버에 영향을 주는 도구는 실행되지 않는다).
- guest 가 분명히 false 가 아니면(집 밖 접속) 기본 도구만 주고, 대화 맥락도 따로 둔다
  (마을 주소가 인터넷에 열려 있어도 시청 기록·메모리·집주인과 나눈 대화가 새지 않게).
- 대화 맥락은 디스코드 채널과 섞이지 않게 별도 키로 저장한다.
"""
from __future__ import annotations

import asyncio
import hmac
import logging

from aiohttp import web

from ai.rag_engine import a_query
from config import settings
from core.conversation_store import log_message

log = logging.getLogger("village")

CONVERSATION_KEY = "village:chat"
GUEST_KEY = "village:guest"
MAX_TEXT = 4000
BODY_MAX = 65536
ANSWER_TIMEOUT = 110   # 마을 쪽 제한(120초)보다 조금 짧게

_slots = asyncio.Semaphore(2)
_runner: web.AppRunner | None = None


def _error(status: int, msg: str) -> web.Response:
    return web.json_response({"ok": False, "error": msg}, status=status)


async def handle_chat(request: web.Request) -> web.Response:
    token = request.headers.get("X-Village-Token", "")
    if not settings.VILLAGE_CHAT_TOKEN or not hmac.compare_digest(
            token.encode(), settings.VILLAGE_CHAT_TOKEN.encode()):
        return _error(403, "forbidden")
    try:
        data = await request.json()
    except ValueError:
        return _error(400, "bad json")
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        return _error(400, "보낼 메시지가 없습니다")
    text = text.strip()[:MAX_TEXT]
    guest = data.get("guest") is not False
    key = GUEST_KEY if guest else CONVERSATION_KEY
    try:
        async with asyncio.timeout(ANSWER_TIMEOUT):
            async with _slots:
                reply = await a_query(key, text, caller_is_admin=False, basic_tools_only=guest)
    except TimeoutError:
        return web.json_response({"ok": False, "error": "답이 너무 오래 걸려요. 잠시 뒤 다시 물어봐 주세요"})
    except Exception:
        log.exception("마을 대화 답변 실패")
        return web.json_response({"ok": False, "error": "지금은 답을 만들지 못했어요"})
    log_message(key, "외부 방문자" if guest else "마을 방문자", text, direction="in")
    log_message(key, "아메하나", reply, direction="out")
    return web.json_response({"ok": True, "reply": reply})


def build_app() -> web.Application:
    app = web.Application(client_max_size=BODY_MAX)
    app.router.add_post("/chat", handle_chat)
    return app


async def start() -> bool:
    """입구를 연다. 포트 충돌 같은 실패로 봇이 죽지 않게 False 만 돌려준다."""
    global _runner
    if not settings.VILLAGE_CHAT_TOKEN or _runner is not None:
        return False
    runner = web.AppRunner(build_app(), access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner, settings.VILLAGE_CHAT_HOST, settings.VILLAGE_CHAT_PORT).start()
    except OSError as e:
        log.warning("마을 대화 입구를 열지 못함: %s", e)
        await runner.cleanup()
        return False
    _runner = runner
    log.info("마을 대화 입구: %s:%d", settings.VILLAGE_CHAT_HOST, settings.VILLAGE_CHAT_PORT)
    return True


async def stop() -> None:
    global _runner
    if _runner is not None:
        await _runner.cleanup()
        _runner = None

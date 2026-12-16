"""
proxmox-village(마을 서버) 중계 클라이언트 — 얇은 연결만 담당한다.

- ask(to, text): 비동기. 디스코드에서 받은 질문을 마을 /api/ask 로 넘겨, 담당
  캐릭터(마을이 들고 있는 대화/모델/키)의 답만 받아 온다. cogs/village.py 가 쓴다.
- post_event(...): 동기(requests). 부하 제어(loadshed) 같은 외부 사건을 마을 /api/event
  로 알려, 마을에서 '비서 → 담당' 전달(업무지시) 연출이 보이게 한다. loadshed 가 쓴다.

주소는 settings.VILLAGE_URL(.env PROXMOX_VILLAGE_URL). 비어 있으면 아무 것도 하지 않고
조용히 (ok=False / False) 를 돌려준다 — 봇의 기존 동작에는 영향이 없다.
"""
from __future__ import annotations

import logging

from config import settings

log = logging.getLogger("village")


def enabled() -> bool:
    return bool(settings.VILLAGE_URL)


async def ask(to: str, text: str) -> dict:
    """마을 /api/ask 로 질문을 넘겨 담당 캐릭터의 답을 받아 온다.
    반환: {"ok": bool, "reply": str, "to": str, "cid": str} 또는 {"ok": False, "error": str}."""
    if not settings.VILLAGE_URL:
        return {"ok": False, "error": "마을 서버가 설정되지 않았어요 (PROXMOX_VILLAGE_URL)"}
    to = (to or "").strip()
    text = (text or "").strip()
    if not to or not text:
        return {"ok": False, "error": "대상 또는 질문이 비었어요"}
    import aiohttp

    url = settings.VILLAGE_URL + "/api/ask"
    timeout = aiohttp.ClientTimeout(total=max(5, settings.VILLAGE_TIMEOUT))
    try:
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.post(url, json={"to": to, "text": text}) as r:
                data = await r.json(content_type=None)
    except Exception as e:  # 네트워크/파싱 실패는 봇을 죽이지 않고 메시지로
        log.warning("village ask 실패: %s", e)
        return {"ok": False, "error": f"마을 서버에 연결하지 못했어요 ({type(e).__name__})"}
    if not isinstance(data, dict):
        return {"ok": False, "error": "마을 서버 응답을 이해하지 못했어요"}
    return data


def post_event(from_: str, to: str, kind: str = "", icon: str = "📦",
               say: str = "", reply: str = "") -> bool:
    """마을 /api/event 로 '전달(심부름)' 사건을 남긴다(연출 전용, 읽기 전용).
    동기 함수 — loadshed 같은 동기 코드에서 바로 부를 수 있다. 실패는 조용히 False."""
    if not settings.VILLAGE_URL:
        return False
    import requests

    try:
        r = requests.post(
            settings.VILLAGE_URL + "/api/event",
            json={"from": from_, "to": to, "kind": kind, "icon": icon,
                  "say": say, "reply": reply},
            timeout=5,
        )
        return r.status_code == 200
    except Exception as e:
        log.debug("village post_event 실패: %s", e)
        return False

"""시스템 담당자 - 인물 한 명이 실제 프로그램 하나를 책임지고, 자기 시스템이 기능을 잃지 않게 다른 담당자와 아웅다웅 협상한다.

| 시스템 (실제)                              | 거리의 시설                     | 담당 (기본)  | 지키려는 것                                   |
|-------------------------------------------|--------------------------------|-------------|----------------------------------------------|
| 전체 조정                                   | ZEEPS 편집국 대표실        | 애순이       | 목표 순서: 시청·독서 > 서버 95% > 자료 등록       |
| Plex 시청 (Plex Media Server)              | ZEEPS 영상콘텐츠팀 상영관              | 소라         | 지금 보는 손님이 버퍼링 없이                     |
| flaskfarm (plex_mate rclone 새로 고침, GDS) | 영상팀 이야기 배급소            | 이나연     | 새 영상이 Plex에 빨리 등록                       |
| 북오아시스 (웹 서가 + MariaDB + 스캐너)      | 편집국 서가 모니터링               | 정하린         | 책 열람이 빠르고, 새 책이 서가에 제때 등록         |
| bookoasis_assistant (웹툰/웹소설 다운로드)   | 편집국 원고 운반 자동화 봇          | 강태오     | 기다무 대여권을 놓치지 않고 최대한 받기             |
| YM_PLAYER (Plex/텔레그램/IPTV 재생)         | 영상팀 송출 모니터              | 이나연     | 텔레그램/IPTV 시청이 끊기지 않게                  |
| Tautulli (시청 집계)                        | 영상팀 시청 집계 모니터          | 배수진         | 관객 집계가 멈추지 않게                           |
| 서버 조절 (부하 단계)                        | 메인 서버                          | 권지아         | 부하 지수 95% 아래                                |
| LiteLLM                                    | 시설관리팀 리소스 중계탑               | 고민수       | 거리 사람들의 주문(LLM)이 막히지 않게               |
| vaultwarden                                | 거리 열쇠지기 탑                 | 서경호     | 열쇠 금고가 늘 열려 있게                          |
| docker-warproxy                            | 택배 영업소                   | 탁기범       | 바깥 택배가 오갈 수 있게                          |
| ClamAV (호스트 zeeps)                       | 보안 점검(바이러스 검사)               | 류하은         | 바이러스 검사를 거르지 않게                  |
| rclone zeeps_member 업로드 (스테이징)         | 클라우드로 가는 원고 업로드        | 민재현       | 로컬에 쌓인 짐을 제때 서울로                       |

- 담당은 .env PORING_STEWARDS="ff=이나연,bookoasis=정하린,..."로 바꾼다. 담당자가 교대(rotation)로 쉬는 중이면 같은 소속의
  다른 인물이 대신 맡는다(없으면 조정자).
- prompt_block(이름): 매시 판단 프롬프트에 "내가 맡은 시스템"과 실제 상태가 들어간다 - 그래서 담당자는 자기 시스템을
  걱정하고, 다른 담당자에게 따지거나 부탁한다.
- council(): 실제 결정을 내려야 할 때(기다무 시간대, 앱 업데이트) 관련 담당자들이 돌아가며 자기 시스템 입장을 말하고,
  조정자(애순이)가 목표 순서에 맞게 결론을 낸다. 결론은 JSON으로 받아 코드의 안전장치를 다시 통과해야 실제로 실행된다.
"""
from __future__ import annotations

import os

from . import loadshed
from ._log import pf_print as print  # print()를 봇 로그로
from .clock import now_kst

CHAIR = "애순이"

SYSTEMS = {
    "chair": {"label": "전체 조정", "facility": "편집국 대표실", "steward": CHAIR,
              "wants": "지금 돌아가는 일(재생·웹툰 받기·영상 입고·인코딩·서가 등록)이 최대한 많이, 빨리 끝나게 사람과 서버 힘을 몰아 준다 "
                       "(순서: 시청·독서 > 서버 95% > 자료 등록)"},
    "plex": {"label": "Plex 시청", "facility": "영상팀 상영관", "steward": "소라",
             "wants": "지금 영상을 보는 손님이 버퍼링 없이 끝까지 보게 한다 - 시청 중엔 다른 일이 양보해야 한다"},
    "ff": {"label": "flaskfarm (plex_mate rclone 새로 고침·GDS 감시)", "facility": "영상팀 이야기 배급소", "steward": "이나연",
           "wants": "새 영상이 올라오면 rclone 새로 고침으로 Plex에 빨리 등록되게 한다 (새벽 정기 새로 고침 포함)"},
    "bookoasis": {"label": "북오아시스 (웹 서가·MariaDB·스캐너)", "facility": "편집국 서가 모니터링", "steward": "정하린",
                  "wants": "책 열람이 빠르고, 새로 들어온 책이 스캐너로 제때 서가(DB)에 등록되게 한다"},
    "assistant": {"label": "bookoasis_assistant (웹툰/웹소설 다운로드)", "facility": "편집국 원고 운반 자동화 봇",
                  "steward": "강태오",
                  "wants": "기다무 대여권을 놓치지 않고 웹툰/웹소설을 최대한 많이 받아 북오아시스에 등록 요청한다"},
    "ym_player": {"label": "YM_PLAYER (Plex/텔레그램/IPTV 재생)", "facility": "영상팀 송출 모니터", "steward": "이나연",
                  "wants": "텔레그램·IPTV·라디오 중계와 Plex 재생이 끊기지 않게 한다"},
    "tautulli": {"label": "Tautulli (시청 집계)", "facility": "영상팀 시청 집계 모니터", "steward": "배수진",
                 "wants": "관객 집계와 재생 알림이 멈추지 않게 한다"},
    "loadshed": {"label": "서버 조절 (부하 단계)", "facility": "메인 서버", "steward": "권지아",
                 "wants": "서버 힘을 남김없이 지금 돌아가는 일에 쓰게 한다 - 95%까지는 늦추지 않고 일을 더 돌리며, "
                         "넘을 때만 꼭 필요한 만큼 잠깐 늦추고 바로 되돌린다"},
    "litellm": {"label": "LiteLLM", "facility": "시설관리팀 리소스 중계탑", "steward": "고민수",
                "wants": "거리 사람들의 주문(LLM 요청)이 막히지 않게 한다"},
    "vaultwarden": {"label": "vaultwarden", "facility": "거리 열쇠지기 탑", "steward": "서경호",
                    "wants": "열쇠 금고가 늘 열려 있게 한다 (절대 끄지 않음)"},
    "warproxy": {"label": "docker-warproxy", "facility": "택배 영업소", "steward": "탁기범",
                 "wants": "바깥으로 나가는 택배가 필요할 때 오갈 수 있게 한다 (놀 때는 쉬어도 됨)"},
    "clamav": {"label": "ClamAV (호스트 바이러스 검사)", "facility": "보안 점검(바이러스 검사)", "steward": "류하은",
               "wants": "정기 바이러스 검사를 너무 오래 거르지 않게 한다"},
    "upload": {"label": "rclone zeeps_member 업로드 (로컬 스테이징)", "facility": "클라우드로 가는 원고 업로드",
               "steward": "민재현", "wants": "로컬에 쌓인 짐을 제때 서울(드라이브)로 올려 창고가 넘치지 않게 한다"},
}

# loadshed/facilities가 쓰는 실제 이름 -> 시스템
NAME_TO_SYSTEM = {"bookoasis_assistant.service": "assistant", "upload": "upload", "docker-warproxy": "warproxy",
                  "clamav": "clamav", "clamav-risk-scan.service": "clamav", "clamav-deep-scan.service": "clamav",
                  "bookoasis": "bookoasis", "bookoasis_mariadb": "bookoasis", "bookoasis_redis": "bookoasis",
                  "tautulli": "tautulli", "flaskfarm": "ff", "litellm-proxy": "litellm", "litellm-db": "litellm",
                  "vaultwarden": "vaultwarden", "서버 경보": "loadshed"}


def _overrides() -> dict[str, str]:
    out = {}
    for part in os.getenv("PORING_STEWARDS", "").split(","):
        if "=" in part:
            k, v = (x.strip() for x in part.split("=", 1))
            if k in SYSTEMS and v:
                out[k] = v
    return out


# 에이전트 수를 줄였을 때(PORING_ROLE_AGENTS) 누구를 남길지: 이 순서로 시스템 담당자를 남긴다 (중요한 시스템부터)
PRIORITY = ("chair", "plex", "loadshed", "bookoasis", "ff", "assistant", "ym_player", "tautulli", "litellm", "upload",
            "clamav", "vaultwarden", "warproxy")
# 담당자가 빠지면 그 시스템을 넘겨받는 시스템 (그 담당도 빠졌으면 다시 따라가고, 끝까지 없으면 조정자)
BACKUP = {"ff": "plex", "ym_player": "ff", "tautulli": "plex", "assistant": "bookoasis", "upload": "bookoasis",
          "litellm": "loadshed", "clamav": "loadshed", "vaultwarden": "loadshed", "warproxy": "loadshed",
          "plex": "chair", "bookoasis": "chair", "loadshed": "chair"}


def _limit() -> int:
    """역할 있는 인물 중 LLM 에이전트로 쓸 수 (PORING_ROLE_ONLY일 때만, 기본 5, 0이면 모두)"""
    if os.getenv("PORING_ROLE_ONLY", "1") in ("0", "false", "False", ""):
        return 0
    try:
        return max(0, int(os.getenv("PORING_ROLE_AGENTS", "5")))
    except ValueError:
        return 5


def _default(key: str) -> str:
    return _overrides().get(key) or SYSTEMS[key]["steward"]


def kept_names() -> list[str]:
    """에이전트로 남는 담당자들 (PRIORITY 순서로 앞에서 _limit()명, 조정자는 늘 포함)"""
    order = list(dict.fromkeys([CHAIR] + [_default(k) for k in PRIORITY if k in SYSTEMS]
                               + [_default(k) for k in SYSTEMS]))
    n = _limit()
    return order[:n] if n else order


def _assigned(key: str) -> str:
    """에이전트 수를 줄였으면 빠진 담당자의 시스템을 BACKUP을 따라 남은 사람에게"""
    kept = set(kept_names())
    k, seen = key, set()
    while k in SYSTEMS and k not in seen:
        seen.add(k)
        name = CHAIR if k == "chair" else _default(k)
        if name in kept:
            return name
        k = BACKUP.get(k, "chair")
    return CHAIR


def role_names() -> set[str]:
    """맡은 역할(시스템)이 있는 인물 이름들 - 조정자 포함, PORING_STEWARDS로 바꾼 담당도 (역할 없는 인물은 LLM 에이전트에서 뺀다).
    PORING_ROLE_AGENTS(기본 5)명으로 줄였으면 남은 사람들만"""
    return set(kept_names())


def roles_of(name: str) -> list[str]:
    """그 인물이 맡은 시스템 키들 (빠진 담당자에게서 넘겨받은 것 포함)"""
    return [k for k in SYSTEMS if _assigned(k) == name]


def steward(key: str, agents: list[dict] | None = None) -> str:
    """지금 그 시스템을 맡은 사람 (담당자가 쉬는 중이면 같은 소속의 다른 인물, 없으면 조정자)."""
    want = _assigned(key)
    if agents is None:
        try:
            from .agents import load_agents
            agents = load_agents()
        except Exception:  # noqa: BLE001
            return want
    names = {a["name"]: a for a in agents}
    if want in names:
        return want
    try:
        from .agents import _base_agents
        company = next((a.get("company") for a in _base_agents() if a["name"] == want), "")
    except Exception:  # noqa: BLE001
        company = ""
    taken = {_assigned(k) for k in SYSTEMS}
    alt = [a["name"] for a in agents if company and a.get("company") == company and a["name"] not in taken]
    alt = alt or [a["name"] for a in agents if company and a.get("company") == company]
    return alt[0] if alt else (CHAIR if CHAIR in names else want)


def owned_by(name: str, agents: list[dict] | None = None) -> list[str]:
    return [k for k in SYSTEMS if k != "chair" and steward(k, agents) == name]


def for_name(real: str) -> str | None:
    """loadshed/facilities의 실제 이름 -> 시스템 키"""
    return NAME_TO_SYSTEM.get(real)


# ===================================================================== 상태 (숫자만, 제목·계정 없음)
def status_line(key: str, data: dict | None = None) -> str:
    data = data if data is not None else loadshed._load()
    hosts = data.get("hosts") or {}
    plex01 = hosts.get("plex01") or {}
    if key == "plex":
        p = plex01.get("playing")
        return ("지금 재생 " + ("모름" if p is None else f"{p}개") + (" · 버벅임 있음" if plex01.get("struggling") else ""))
    if key == "loadshed":
        return " · ".join(f"{h} {int(st.get('stage', 0))}단계 지수 {st.get('last_cpu', '?')}%" for h, st in hosts.items())
    if key in ("assistant", "upload", "warproxy"):
        name = {"assistant": "bookoasis_assistant.service", "upload": "upload", "warproxy": "docker-warproxy"}[key]
        slowed = [t for st in hosts.values() for t in (st.get("throttled") or {}).values() if t.get("name") == name]
        shed = [h for h, st in hosts.items() if name in (st.get("shed") or {})]
        bits = (["지금 서버 조절이 늦춰 둠"] if slowed else []) + (["지금 서버 조절이 쉬게 함"] if shed else [])
        if key == "assistant":
            try:
                from . import waitfree
                last = (waitfree._state().get("applied") or [])[-1:]
                if last:
                    bits.append(f"기다무 시간대 {last[0]['start']:02d}~{last[0]['end']:02d}시")
            except Exception:  # noqa: BLE001
                pass
        if key == "assistant":   # 원고 입고 대기열 (bookoasis_assistant의 드라이브 변경 감시)
            try:
                from . import gdw_queue
                q = gdw_queue.line(gdw_queue.digest(gdw_queue.fetch(timeout=4))) if gdw_queue.enabled() else ""
                if q:
                    bits.append(q)
            except Exception:  # noqa: BLE001
                pass
        return " · ".join(bits) or "평소대로 일하는 중"
    if key in ("bookoasis", "ym_player"):
        try:
            from . import updater
            a = updater._state().get(key) or {}
            pend = a.get("pending") or {}
            return ("새 버전 대기 중 (" + ("받기로 함" if pend.get("update") else "미룸") + ")") if pend else "평소대로"
        except Exception:  # noqa: BLE001
            return "평소대로"
    return ""


# 지금 돌아가는 일 (loadcause의 원인 -> 그 일을 맡은 시스템)
WORK = {"webtoon": ("웹툰·원고 내려받기와 북오아시스 입고", "assistant"),
        "download": ("Plex 새 영상 내려받기·입고", "ff"),
        "encode": ("텔레그램 자동 올리기 인코딩", "ym_player"),
        "scan": ("바이러스 검사", "clamav")}
WORK_FRESH_MIN = 15
WORK_MIN_CPU = float(os.getenv("PORING_WORK_MIN_CPU", "10"))   # 이만큼(코어 하나의 %)은 써야 "돌아가는 일"로 친다


def work_block(data: dict | None = None, agents: list[dict] | None = None) -> str:
    """[지금 돌아가는 일] 재생 수와 서버가 실제로 하고 있는 일(loadshed가 매분 가려낸 원인) - 에이전트들이 이 일을
    최대한 열심히 해내는 이야기를 하게. 측정이 오래됐으면 그 서버는 뺀다."""
    from datetime import timedelta
    data = data if data is not None else loadshed._load()
    since = (now_kst() - timedelta(minutes=WORK_FRESH_MIN)).isoformat()
    hosts = {h: st for h, st in (data.get("hosts") or {}).items() if st.get("at", "") >= since}
    if not hosts:
        return ""
    lines = []
    playing = sum(int(st.get("playing") or 0) for st in hosts.values())
    if playing:
        lines.append(f"- 영상 재생 {playing}개" + (" (버벅임 있음 - 먼저 풀어야 함)" if any(st.get("struggling") for st in hosts.values()) else "")
                     + f" - 담당 {steward('plex', agents)}")
    # 여러 일이 함께 돌면 다 잡는다: 종류별 CPU 합(shares)이 WORK_MIN_CPU 이상이면 모두 (가려낸 원인 하나는 기준 아래여도 넣는다)
    found: dict[str, tuple[float, str]] = {}
    for st in hosts.values():
        c = st.get("cause") or {}
        if c.get("at", "") < since:
            continue
        shares, names = c.get("shares") or {}, c.get("names") or {}
        for k in WORK:
            cpu = float(shares.get(k) or 0)
            if (cpu >= WORK_MIN_CPU or k == c.get("cause")) and cpu >= found.get(k, (-1.0, ""))[0]:
                top = f"{names[k]} {cpu:.0f}%" if names.get(k) and cpu else (c.get("top", "") if k == c.get("cause") else "")
                found[k] = (cpu, top)
    for k, (_cpu, top) in sorted(found.items(), key=lambda kv: kv[1][0], reverse=True):
        label, key = WORK[k]
        lines.append(f"- {label}" + (f" ({top})" if top else "") + f" - 담당 {steward(key, agents)}")
    if not lines:
        lines.append("- 지금 눈에 띄게 돌아가는 일은 없다 - 밀린 일(웹툰 받기·영상 입고·텔레그램 올리기)을 당겨서 할 때")
    return ("[지금 돌아가는 일 - 이 일들을 최대한 많이, 빨리 끝내는 게 우리 일이다]\n" + "\n".join(lines) + "\n"
            "일 이야기를 할 때는 이 일들의 진행(얼마나 됐는지, 어디가 막혔는지, 누가 도우면 빨라지는지)을 먼저 말한다. "
            "서버 부하 단계는 일을 실제로 막을 때만 꺼내는 조건일 뿐 이야기의 주제가 아니다.")


def prompt_block(name: str, agents: list[dict] | None = None) -> str:
    keys = owned_by(name, agents)
    if name == steward("chair", agents):
        keys = ["chair"] + keys
    if not keys:
        return ""
    data = loadshed._load()
    lines = [f"- {SYSTEMS[k]['facility']} (실제: {SYSTEMS[k]['label']}) - 내가 지킬 것: {SYSTEMS[k]['wants']}"
             + (f" / 지금: {s}" if (s := status_line(k, data)) else "") for k in keys]
    work = work_block(data, agents)
    return ("[내가 맡은 거리 시설 - 실제 서버 프로그램]\n" + "\n".join(lines) + "\n"
            "내 시설이 지금 하는 일을 최대한 열심히, 많이 해내는 게 내 몫이다 - 진행을 챙기고, 막히면 풀 방법을 찾고, "
            "다른 시설 때문에 내 일이 밀리면 그 담당자에게 따지거나 부탁하고, 내 시설이 남의 일을 막으면 양보할 줄도 안다. "
            "다만 거리의 순서(시청·독서 > 서버 안정 > 자료 등록)는 넘지 않는다."
            + (f"\n\n{work}" if work else ""))


# ===================================================================== 조율 회의
def council(topic: str, facts: str, parties: list[str], decision_spec: str, *, chair_key: str = "chair",
            rounds: int = 1, speak=None, conclude=None, post=None) -> dict:
    """담당자들이 돌아가며 자기 시스템 입장을 말하고(rounds바퀴) 조정자가 결론(JSON)을 낸다.
    parties: 시스템 키 (말하는 순서). decision_spec: 조정자에게 줄 JSON 형식 설명.
    반환 {"decision": dict, "lines": [{"speaker", "system", "line"}], "chair": 이름}"""
    from . import agents as ag, chronicle, memory
    agents = ag.load_agents()
    by_name = {a["name"]: a for a in agents}
    now = now_kst()
    chair = steward(chair_key, agents)
    seats = [(k, steward(k, agents)) for k in dict.fromkeys(parties) if k in SYSTEMS]
    seats = [(k, n) for k, n in seats if n in by_name and n != chair]
    if post is None:
        def post(agent_name: str, text: str) -> None:
            a = by_name.get(agent_name)
            if a:
                ag._post(a, text)
            else:
                ag._post_as(agent_name, text)
    head = f"-# 🛡️ 시설 조율 · {now:%H:%M} · {topic}"
    lines: list[dict] = []

    def _speak(key: str, name: str) -> str:
        a = by_name[name]
        talk = "\n".join(f"{t['speaker']}({SYSTEMS[t['system']]['facility']}): {t['line']}" for t in lines) or "(아직 없음)"
        asleep = ag._asleep(a, now.hour)
        user = (f"[시설 조율] {topic}\n[실제 상황 - 숫자]\n{facts}\n\n[내가 맡은 시설] {SYSTEMS[key]['facility']} "
                f"(실제: {SYSTEMS[key]['label']}) - {SYSTEMS[key]['wants']}\n[지금까지 오간 말]\n{talk}\n\n"
                + ("나는 지금 자는 중이라 미리 남겨 둔 메모로 의견을 낸다. " if asleep else "")
                + "내 시설 입장에서 할 말을 1~2문장으로 해라. 초점은 내 시설이 지금 하는 일을 멈추지 않고 최대한 해내는 것이다 - "
                "일을 줄이자는 말보다 어떻게 하면 일을 계속(또는 더) 돌릴 수 있는지를 먼저 말한다. 내 일에 손해면 따지거나 조건을 걸고, "
                "남의 말에 반박해도 된다. 숫자 근거를 하나는 넣고, 거리 순서(시청·독서 > 서버 안정 > 자료 등록)는 인정한다. 작품 제목·계정은 말하지 않는다.\n"
                + ag._voice(a) + '\nJSON으로만: {"say": "할 말"}')
        if speak is not None:
            return speak(key, name, user)
        from .llm import llm_json
        out = llm_json(ag._system(a), user, temperature=0.8, timeout=45, tag=f"시설 조율 {name}", agent=name) or {}
        return str(out.get("say") or "").strip()[:280]

    for _ in range(max(1, rounds)):
        for key, name in seats:
            say = _speak(key, name)
            if not say:
                continue
            note = "📝 " if ag._asleep(by_name[name], now.hour) else ""
            lines.append({"speaker": name, "system": key, "line": say})
            post(name, f"{head}\n{note}{say}")
    talk = "\n".join(f"{t['speaker']}({SYSTEMS[t['system']]['label']}): {t['line']}" for t in lines)
    chair_user = (f"[시설 조율 - 내가 정한다] {topic}\n[실제 상황]\n{facts}\n[담당자들 의견]\n{talk or '(의견 없음)'}\n\n"
                  "목표 순서(1 시청·독서가 불편 없게 2 서버 부하 95% 아래 3 자료를 최대한 DB에)에 맞게, 담당자들 말 중 "
                  "근거가 맞는 쪽을 골라 결론을 낸다. 지금 돌아가는 일을 최대한 살려서 끝까지 해내는 안을 고르고, 늦추는 것은 "
                  "시청·독서나 서버가 정말 위험할 때만 최소로. 한쪽만 이기게 하지 말고 서로 조금씩 양보하는 안이 있으면 그걸로.\n"
                  f"{decision_spec}\n'say'에는 내 말투로 결론을 알리는 1~2문장(누구 말을 받아들였는지)을 넣는다.")
    if conclude is not None:
        decision = conclude(chair_user) or {}
    else:
        from .llm import llm_json
        ca = by_name.get(chair)
        decision = llm_json(ag._system(ca) if ca else "너는 거리 시설 조정자다.", chair_user, temperature=0.3,
                            timeout=60, tag="시설 조율 결론", agent=chair, smart=True) or {}
    say = str(decision.get("say") or "").strip()[:300]
    if say:
        post(chair, f"{head}\n**{say}**")
    summary = f"{topic}: {say or decision.get('reason') or '결론 없음'}"
    try:
        chronicle.record_event("조율", topic, summary, [chair] + [n for _, n in seats])
        for n in [chair] + [n for _, n in seats]:
            memory.remember(n, f"시설 조율 '{topic}'에 참여 - {say or decision.get('reason', '')}", 5,
                            [m for m in [chair] + [x for _, x in seats] if m != n], "조율")
    except Exception as e:  # noqa: BLE001
        print(f"[시설 조율] 기록 실패: {e}")
    return {"decision": decision, "lines": lines, "chair": chair}

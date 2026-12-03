"""
[3단계] 오아시스 거리 LLM 에이전트 - 스스로 판단하며 사는 인물 (1번 애순이, 2번 소라, 최대 5명).

배경 인물 25명은 규칙(일정+상태)으로 움직이고 작가(LLM 한 번)가 대사를 대신 써 주지만, 에이전트는
각자 자기 LLM 턴을 갖는다. 매시 회차마다:

  관찰(지각) → 판단 → 행동 → 기억 → 상태 갱신

1) 지각: 지금 시각/날씨/바깥 신호, 평소 루틴, 자기 상태(life.py), 관련 기억(memory.py), 받은편지함
   (세계 엔진이 터뜨린 사건/소문, 다른 에이전트의 메시지), 애순이는 지난 회차 이후 카톡에서 실제 사람들과
   나눈 대화까지. 세계 엔진의 사건 계획과 작가 회의 줄거리는 보지 못한다(미래를 모른다).
2) 판단(LLM JSON): 이번 시간 어디서 무엇을 하는지, 속마음, 다음 계획, 마음의 변화, 남길 기억,
   그리고 필요하면 다른 에이전트에게 연락(메신저/직접 만남).
3) 대화: 연락하면 두 에이전트가 한 턴씩 번갈아 말한다. 턴마다 말하는 사람의 LLM이 "자기 상태와 기억만"
   보고 다음 말을 정한다(서로의 속은 모른다). 각자 자기 디스코드 계정으로 에이전트 대화 채널에 올린다.
4) 실패하면(LLM 장애/형식 오류) 그 인물은 이번 시간 평소 루틴(규칙)대로 움직인다 - 방송이 끊기지 않게.

에이전트 목록: poring_food/data/agents.json (최대 MAX_AGENTS명). 디스코드 계정은 core/side_accounts.py.
"""
from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta

from . import (arcade, book_watch, characters, chronicle, decor, facilities, handover, hobbies, kpi, life, live, memory, milestones, newcomers, novelty,
               levels, raids,
               outbox, plex_watch, projects, rotation, news, runtime, signals, street_mail, townmap, villains, world, worldcfg)
from .clock import now_kst
from .josa import j
from ._log import pf_print as print  # print()를 봇 로그로 (systemd에서 stdout 버퍼링 방지)
from .config import DATA_DIR, DISCORD_BOT_V2_DB_PATH, STATE_DIR
from .llm import agent_model, llm_json
from config import settings as bot_settings

AGENTS_PATH = os.path.join(DATA_DIR, "agents.json")
STATE_PATH = os.path.join(STATE_DIR, "agents_state.json")
DIALOGUES_PATH = os.path.join(STATE_DIR, "dialogues.jsonl")  # story.py와 같은 파일 (조회 도구가 같이 읽는다)

MAX_AGENTS = int(os.getenv("PORING_AGENT_MAX", "50"))
# 역할(시스템 담당)이 있는 인물만 에이전트로 (교대·빌런 없이). 0이면 예전처럼 모든 인물 + 교대
ROLE_ONLY = os.getenv("PORING_ROLE_ONLY", "1") not in ("0", "false", "False", "")
# 인물들이 정해 둔 시각에 다시 모이는 모임 (서버 관리는 이슈가 생길 때 ops_talk가) - 기본 끔
SCHEDULED_MEETINGS = os.getenv("PORING_SCHEDULED_MEETINGS", "0") not in ("0", "false", "False", "")
MAX_INBOX = 20
MAX_LOG = 24
MAX_TURNS = int(os.getenv("PORING_AGENT_MAX_TURNS", "6"))                  # 대화 한 번의 최대 발언 수
MAX_CONVOS_PER_DAY = int(os.getenv("PORING_AGENT_MAX_CONVOS_PER_DAY", "48"))
MAX_CONVOS_PER_HOUR = int(os.getenv("PORING_AGENT_CONVOS_PER_HOUR", "3"))       # 한 시간에 동시에 벌어지는 대화 수
STATUS_DIGEST = os.getenv("PORING_AGENT_STATUS_DIGEST", "1") not in ("0", "false", "False", "")
TYPING_DELAY = (float(os.getenv("PORING_AGENT_DELAY_MIN", "3")), float(os.getenv("PORING_AGENT_DELAY_MAX", "8")))
DECIDE_TIMEOUT_SEC = 45
# 매시 판단을 동시에 몇 명씩 할지 - 기본 모델(무료 Gemini는 분당 15회라 1)과 인물 전용 모델(groq는 계정당 분당 8000토큰이라 2)을
# 따로 센다. 판단이 다 끝나야 대화가 시작되므로, 여기가 매시 회차에서 디스코드가 조용한 시간을 정한다.
DECIDE_PARALLEL = int(os.getenv("PORING_AGENT_DECIDE_PARALLEL", "1"))
DECIDE_PARALLEL_OWN = int(os.getenv("PORING_AGENT_DECIDE_PARALLEL_OWN", "2"))
# 시간 안의 파급 라운드 - 대화/소문/단톡방 언급을 겪은 사람이 같은 시간 안에 다시 반응해서(LLM 1회) 새 연락/글로
# 이어진다. 바퀴 수, 한 시간 반응 판단 상한, 한 사람 반응 상한, 반응으로 생기는 대화 상한 (ROUNDS=0이면 끔)
RIPPLE_ROUNDS = int(os.getenv("PORING_RIPPLE_ROUNDS", "3"))                     # 연쇄 깊이 (0이면 끔)
RIPPLE_MAX_REACTIONS = int(os.getenv("PORING_RIPPLE_MAX_REACTIONS", "20"))       # 한 시간 반응 판단 상한 (전체)
RIPPLE_PER_PERSON = int(os.getenv("PORING_RIPPLE_PER_PERSON", "5"))              # 한 사람 한 시간 반응 상한
RIPPLE_PER_PERSON_PER_ROUND = 2     # 한 바퀴에 한 사람이 반응하는 일 수 (서로 다른 일에서 온 것만 따로 - 같은 일은 묶어서 한 번)
RIPPLE_CONVOS_PER_HOUR = int(os.getenv("PORING_RIPPLE_CONVOS_PER_HOUR", "5"))   # 반응으로 생기는 대화 상한
RIPPLE_MAX_TALKS_PER_PERSON = 3     # 한 사람이 한 시간에 하는 대화 수 (처음 판단 1 + 반응 2)
RIPPLE_GROUP_WATCHERS = 3           # 단톡방 새 글을 "본" 사람 중 반응할지 고민해 보는 사람 수 (이름 불린 사람 말고, 무작위)
RIPPLE_MIN_MATTERS = 3              # 스스로 매긴 중요도가 이보다 낮으면 행동했다고 해도 가만히로 본다 (말과 행동이 어긋나지 않게)
RIPPLE_MINUTES = (20, 35, 50)       # 바퀴마다 붙이는 시각 (로그/채널이 실제 한 시간처럼 읽히게)
# 지난 회차 숫자 - 회차 끝 카톡 알림(cogs/poring_food.py)에 쓴다 (예전 디스코드 "정하는 중" 한 줄은 카톡 알림으로 옮겼다)
LAST_TICK: dict = {}
VALID_STATES = ("일하는 중", "개인시간", "이동 중", "자는 중")

# 단톡방 - 멤버만 보고 쓴다 (모두가 보는 곳이라 비밀 얘기는 안 쓴다)
#  - 기관 단톡방(편집국 단톡방/영상팀 단톡방): 그 가게 소속 에이전트 전원 (worldcfg.GROUP_OF)
#  - 사내 단톡방: agents.json에서 "groups"에 넣은 사람
#  채널은 하나로 통일 - 모든 단톡방/대화가 에이전트 대화 채널(PORING_AGENT_CHANNEL_ID)에 머리줄로 구분돼 올라간다.
SHOP_GROUPS = dict(worldcfg.GROUP_OF)            # {회사: 단톡방 이름}
TOWN_GROUP = worldcfg.TOWN_GROUP
GROUP_HEADERS = {TOWN_GROUP: f"-# 🏰 {TOWN_GROUP}", worldcfg.BOOK_GROUP: f"-# 📚 {worldcfg.BOOK_GROUP}",
                 worldcfg.CINEMA_GROUP: f"-# 🔮 {worldcfg.CINEMA_GROUP}"}  # 글마다 머리줄(+시각)로 출처 표시
GROUP_PATH = os.path.join(STATE_DIR, "group_chat.jsonl")
GROUP_MAX_POSTS_PER_DAY = int(os.getenv("PORING_GROUP_MAX_POSTS_PER_DAY", "10"))            # 기관 단톡방 하루 상한
TOWN_GROUP_MAX_POSTS_PER_DAY = int(os.getenv("PORING_TOWN_GROUP_MAX_POSTS_PER_DAY", "24"))  # 사내 단톡방(멤버가 많다)
GROUP_MAX_POSTS_PER_HOUR = int(os.getenv("PORING_GROUP_MAX_POSTS_PER_HOUR", "3"))
GROUP_RECENT = 10

# 엿듣기/소문 - 대화가 끝나면 주변 사람에게 확률적으로 퍼진다 (추가 LLM 호출 없음)
GOSSIP_MAX_RECIPIENTS = 2
GOSSIP_P_SAME_PLACE = 0.6     # 직접 만난 대화를 같은 곳에 있던 사람이 엿들음
GOSSIP_P_COLLEAGUE = 0.25     # 같은 회사 동료에게 말이 돎
GOSSIP_P_REGULAR = 0.3       # 같은 단골 가게(카페/솥뚜껑 주점 등)를 쓰는 사이 - 사장/단골끼리 말이 돈다
GOSSIP_P_OTHER = 0.05
# 담당 업무(kpi.py 자리) - 실제 서비스 수치가 그 자리 담당자의 실적이다
DUTY_BIG_RATIO = 2.0      # 오늘 입고가 평소 하루 평균의 이만큼 이상이면 회사 사건 (하루 한 번)
DUTY_BIG_MIN = 10         # 평균이 작을 때 몇 건만으로 "대량"이 되지 않게
DUTY_SLOW_FROM_HOUR = 18  # 이 시각 이후에도 한산하면 담당자가 신경 쓴다 (하루 한 번)
GOSSIP_MESSENGER_FACTOR = 0.4  # 메신저 대화는 잘 안 샌다


# ===================================================================== 목록/저장
def _base_agents() -> list[dict]:
    """agents.json 그대로 (교체 반영 전)."""
    try:
        with open(AGENTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    return [a for a in data.get("agents", []) if isinstance(a, dict) and a.get("name")]


def _rotate(now) -> None:
    """[하루 한 번] 소속별로 에이전트 한 명 <-> 배경 인물 한 명 교체, 채널/연대기/당사자 기억에 남긴다."""
    held = {a["name"]: [f"{p['line']} ({p['source']})" for p in kpi.posts_of(a["name"])] for a in load_agents()}
    swaps = rotation.tick(_base_agents(), MAX_AGENTS)
    if not swaps:
        return
    # 자리 인수인계 - 사람이 바뀌어도 그 자리의 이야기(하던 일/약속/다툼/받은 소식)가 이어지게 (handover.py)
    data = _load_state()
    current = load_agents()
    for company, out_name, in_name in swaps:
        try:
            handover.run(out_name, in_name, company, data, current, _push_inbox, now, held.get(out_name))
        except Exception as e:  # noqa: BLE001 - 인수인계가 실패해도 교체는 그대로
            print(f"[경고] 인수인계 실패 ({out_name}->{in_name}): {e}")
    _save_state(data)
    lines = [f"-# 🔄 {now.month}/{now.day} 오늘의 얼굴들"]
    for company, out_name, in_name in swaps:
        label = "거리" if company == rotation.TOWN_COMPANY else company.split(" ")[0]
        lines.append(f"• {label}: **{in_name}** 씨가 나서고, {out_name} 씨는 한동안 조용히 지내요")
        chronicle.record_event("교체", f"{in_name} 등장 / {out_name} 휴식", company, [in_name, out_name])
        memory.remember(in_name, "요즘 들어 거리 일과 사람들에게 마음이 더 쓰인다. 내 하루를 내가 정해 보기로 했다.", 4, [], "교체")
    _post_as("거리 소식", "\n".join(lines))


def _names_ever_used() -> set[str]:
    """지금은 없지만 예전에 이 세계에 있었던 이름 전부 - 옛 거리 사람, 기억/상태/관계 기록에 남은 이름."""
    from . import rename_migration
    used = set(rename_migration.OLD_TOWN)
    used |= memory.all_names()
    used |= set(life.load_all().keys())
    used |= set(_load_state().keys())
    return {n for n in used if n and not n.startswith("_")}


def move_in_newcomers(drama: str = "") -> dict:
    """[주 1회 / 관리자] 애니메이션 인물들이 거리로 이사 온다. 채널/연대기/모두의 받은편지함(깨우지 않음)에 알린다.
    거리 배경 인물이 상한을 넘으면 먼저 온 새 이웃이 이사 간다. 반환: newcomers.move_in 결과 + moved_out."""
    try:
        with open(AGENTS_PATH, "r", encoding="utf-8") as f:
            reserve = {a.get("name") for a in json.load(f).get("reserve", [])}
    except (OSError, json.JSONDecodeError):
        reserve = set()
    agents = load_agents()
    active = {a["name"] for a in agents}
    existing = {c["name"] for c in characters.load_roster()} | active | {a["name"] for a in _base_agents()} | reserve
    existing |= _names_ever_used()  # 예전에 지운 이름도 다시 쓰지 않는다 (옛 사람의 기억/관계를 물려받지 않게)
    res = newcomers.move_in(existing, drama)
    if not res["added"]:
        return res
    roster = characters.load_roster()
    town_npc = [c for c in roster if c.get("company") == newcomers.COMPANY and c["name"] not in active]
    res["moved_out"] = newcomers.trim(len(town_npc), active)
    now = now_kst()
    lines = [f"-# 🚚 {now.month}/{now.day} 새 이웃이 이사 왔어요 (「{res['drama']}」)"]
    lines += [f"• **{r['name']}** - {r['rank']}, {r['outer_persona']}" for r in res["added"]]
    if res["moved_out"]:
        lines.append(f"-# 📦 {', '.join(res['moved_out'])} 씨는 정든 거리를 떠나 이사 갔어요")
    _post_as("거리 소식", "\n".join(lines))
    names = [r["name"] for r in res["added"]]
    chronicle.record_event("이사", f"새 이웃 {', '.join(names)}", f"「{res['drama']}」 사람들이 거리로 이사 옴", names)
    if res["moved_out"]:
        chronicle.record_event("이사", f"{', '.join(res['moved_out'])} 이사 감", "거리를 떠남", res["moved_out"])
    news = "거리에 새 이웃이 이사 왔다: " + ", ".join(f"{r['name']}({r['rank']})" for r in res["added"])
    data = _load_state()
    for a in agents:
        _push_inbox(data, a["name"], news, "소식", quiet=True)
    _save_state(data)
    return res


def load_agents() -> list[dict]:
    try:
        with open(AGENTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"[경고] 에이전트 목록을 못 읽음: {e}")
        return []
    agents = [a for a in data.get("agents", []) if isinstance(a, dict) and a.get("name")]
    if ROLE_ONLY:   # 맡은 역할(시스템 담당)이 있는 인물만 LLM 에이전트로 - 나머지는 말하지도 판단하지도 않는다 (기록은 그대로)
        from . import stewards
        keep = stewards.role_names()
        agents = [a for a in agents if a["name"] in keep]
    else:
        agents = rotation.apply(agents)  # 하루 한 번 배경 인물과 자리를 바꾼 것 반영
    from . import avatars
    agents = avatars.apply(agents)   # 만든 초상화가 있으면 그 아바타로
    if len(agents) > MAX_AGENTS:
        print(f"[경고] 에이전트는 최대 {MAX_AGENTS}명 - 앞의 {MAX_AGENTS}명만 쓴다.")
    return agents[:MAX_AGENTS]


def names() -> set[str]:
    return {a["name"] for a in load_agents()}


def is_agent(name: str) -> bool:
    return name in names()


def _load_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(data: dict) -> None:
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_PATH)


def _push_inbox(data: dict, name: str, text: str, kind: str, urgent: bool = False, quiet: bool = False) -> None:
    st = data.setdefault(name, {})
    item = {"at": now_kst().isoformat(timespec="minutes"), "kind": kind, "text": text[:300]}
    if urgent:
        item["urgent"] = True  # 이번 시간에 이미 판단했어도 다시 판단한다 (관리자 사건/메시지)
    if quiet:
        item["quiet"] = True  # 다음 판단 때 읽기만 한다 - 이것 때문에 깨우지는 않는다 (담당 실적 갱신)
    st.setdefault("inbox", []).append(item)
    st["inbox"] = st["inbox"][-MAX_INBOX:]


def deliver(name: str, text: str, kind: str, urgent: bool = False, quiet: bool = False) -> None:
    """에이전트 받은편지함에 지각 하나를 넣는다 (사건/소문/메시지). 다음 판단 때 읽는다."""
    data = _load_state()
    _push_inbox(data, name, text, kind, urgent, quiet)
    _save_state(data)


def send_message(to: str, text: str, sender: str = "") -> bool:
    """[관리자 귓속말] 에이전트 받은편지함에 메시지를 넣는다. 보낸 사람 이름을 비우면 '누군가'.
    다음 판단(관리자가 바로 반영을 고르면 지금)에 읽고 반응한다. 없는 이름이면 False."""
    if not is_agent(to):
        return False
    who = (sender or "").strip() or "누군가"
    deliver(to, f"{who}에게서 온 메시지: {text.strip()}", "메시지", urgent=True)
    print(f"[에이전트] 관리자 메시지: {to} <- {who}: {text.strip()}")
    return True


def inject_event(target_list: list[str], detail: str, title: str = "") -> list[str]:
    """[관리자 사건] 세계 엔진에 지금 사건 하나를 넣고 당사자 받은편지함에 바로 전달한다.
    반환: 전달된 에이전트 이름 (대상이 회사/거리면 소속 에이전트 전부, 배경 인물은 장면/일지로 안다)."""
    out = world.inject(title or detail, detail, target_list, load_agents(), characters.load_roster())
    for name, text, kind in out:
        deliver(name, text, kind, urgent=True)
    if out and len(out) > 1:
        # 여러 사람에게 닿은 일은 끝날 때까지 "아직 끝나지 않은 일"로 모두의 지각에 남긴다 (날짜가 바뀌어도)
        # 범위: 회사 하나만 대상이면 그 회사 안의 일, 거리/여러 회사면 거리에 공개, 사람만 지정이면 글에서 짐작
        comps = {chronicle.norm_scope(t) for t in target_list if chronicle.norm_scope(t)}
        town = any(t == world.TOWN for t in target_list)
        scope = None if not comps and not town else ("" if town or len(comps) > 1 else comps.pop())
        chronicle.open_thread(title or detail[:40], detail, scope=scope)
    return [name for name, _, _ in out]


def react_now(detail: str, title: str, key: list[str], targets: list[str] | None = None, kind: str = "설비") -> list[str]:
    """[실제 서버에 일이 생긴 순간, 잠금 안에서] 세상에 바로 알리고 관련 인물이 그 자리에서 반응하게 한다.
    - 세계 사건으로 기록(world.inject, 연대기) + 대상 범위 사람 모두의 받은편지함 (조용히 - 다음 판단 때 본다)
    - key(관련 인물) 중 깨어 있는 사람은 다음 회차를 기다리지 않고 지금 반응한다 (파급 라운드 - 1인 LLM 1회,
      연락/단톡방 글/계획 변경이 실시간 대화로 이어진다). 반환: 지금 반응을 고민한 사람."""
    agents = load_agents()
    by_name = {a["name"]: a for a in agents}
    now = now_kst()
    hk = _hour_key(now)
    out = world.inject(title, detail, targets or [world.TOWN], agents, characters.load_roster(), kind=kind)
    data = _load_state()
    for name, text, k in out:
        _push_inbox(data, name, text, k, quiet=name not in key)
    triggers: dict = {}
    for n in key:
        if n in by_name and not _asleep(by_name[n], now.hour):
            _add_trigger(triggers, n, f"방금 일어난 일: {detail}", f"{kind}:{title}")
    if triggers:
        convo = data.setdefault("_convos", {})
        gc = data.setdefault("_group", {})
        if gc.get("date") != now.strftime("%Y-%m-%d"):
            gc.clear()
            gc.update({"date": now.strftime("%Y-%m-%d"), "counts": {}})
        try:
            talked = _ripple_state(data, hk)["talked"]
            _ripple(triggers, by_name, agents, data, now, hk, talked, convo, gc.setdefault("counts", {}))
        except Exception as e:  # noqa: BLE001
            print(f"[경고] 바로 반응 실패: {e}")
    _save_state(data)
    print(f"[에이전트] 바로 반영: {title} -> {len(out)}명에게 전달, 지금 반응 {', '.join(triggers) or '없음'}")
    return list(triggers)


def target_names() -> list[str]:
    return world.targets(load_agents(), characters.load_roster())


def is_asleep_now(name: str) -> bool:
    agent = next((a for a in load_agents() if a["name"] == name), None)
    return bool(agent) and _asleep(agent, now_kst().hour)


def run_agents_only() -> None:
    """[관리자 바로 반영] 일지/방송 없이 에이전트 회차만 돈다 (급한 소식을 받은 사람만 다시 판단)."""
    from . import processor  # 일지 쪽 모듈 - 에이전트 회차만 돌 때만 필요
    location, activity, _focus, state, _sleeping = processor.get_aesun_detailed_schedule()
    tick(characters.load_roster(), {"애순이": f"{location}에서 {activity} ({state})"})
    post_town_view()


def _hour_key(now) -> str:
    return now.strftime("%Y-%m-%d %H")


def current(name: str) -> dict | None:
    """이번 시간에 그 에이전트가 정한 행동 (없으면 None - 규칙 일정으로 대신)."""
    st = _load_state().get(name, {})
    d = st.get("decision")
    if d and d.get("hour") == _hour_key(now_kst()):
        return d
    return None


def latest(name: str, max_age_h: int = 1) -> dict | None:
    """가장 최근 판단이 max_age_h시간 이내면 그걸 (몇 시간마다 판단하는 에이전트는 그사이에도 그 행동을 이어간다)."""
    d = _load_state().get(name, {}).get("decision")
    if not d:
        return None
    try:
        age = (now_kst() - datetime.strptime(d["hour"], "%Y-%m-%d %H")).total_seconds() / 3600
    except (KeyError, ValueError):
        return None
    return d if age < max_age_h else None


def active(name: str) -> dict | None:
    """지금 유효한 그 에이전트의 행동 (이번 시간 판단, 또는 판단 주기 안의 최근 판단)."""
    agent = next((a for a in load_agents() if a["name"] == name), None)
    return latest(name, _every(agent)) if agent else None


def _every(agent: dict) -> int:
    try:
        return max(1, int(agent.get("decide_every") or 1))
    except (TypeError, ValueError):
        return 1


def _due(agent: dict, hour: int) -> bool:
    """이번 시간이 판단할 차례인가. 사람마다 시각을 흩어 놓는다(모두 같은 시간에 몰리지 않게)."""
    every = _every(agent)
    return every == 1 or (hour + sum(map(ord, agent["name"]))) % every == 0


def _asleep(agent: dict, hour: int) -> bool:
    s, e = (agent.get("sleep") or [2, 6])[:2]
    return s <= hour < e if s <= e else (hour >= s or hour < e)


# ===================================================================== 단톡방 (회사 / 거리)
def _group_channel(group: str) -> int:
    """채널은 하나로 통일 - 모든 단톡방이 에이전트 대화 채널에 올라간다 (머리줄로 어느 방인지 구분)."""
    if group == TOWN_GROUP or group in SHOP_GROUPS.values():
        return bot_settings.PORING_AGENT_CHANNEL_ID
    return 0


def _shop_group(company: str) -> str:
    return SHOP_GROUPS.get(company, "")


def _groups_of(agent: dict) -> list[str]:
    groups = [_shop_group(agent.get("company", ""))] if _shop_group(agent.get("company", "")) else []
    groups += [g for g in (agent.get("groups") or []) if g not in groups]
    return [g for g in groups if _group_channel(g)]


def _has_group(agent: dict) -> bool:
    return bool(_groups_of(agent))


def _group_recent(group: str, hours: int = 24, limit: int = GROUP_RECENT) -> list[dict]:
    if not os.path.exists(GROUP_PATH):
        return []
    since = (now_kst() - timedelta(hours=hours)).isoformat()
    out = []
    with open(GROUP_PATH, "r", encoding="utf-8") as f:
        for line in f:
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            if m.get("at", "") >= since and m.get("group") == group:
                out.append(m)
    return out[-limit:]


def _group_block(agent: dict, st: dict) -> str:
    last_seen = (st.get("decision") or {}).get("hour", "")
    blocks = []
    for group in _groups_of(agent):
        who = "가게 사람들" if group in SHOP_GROUPS.values() else "거리 사람들"
        lines = []
        for m in _group_recent(group):
            new = " (새 글)" if m["at"][:13].replace("T", " ") >= last_seen and m["name"] != agent["name"] else ""
            lines.append(f"- {m['at'][5:16].replace('T', ' ')} {m['name']}: {m['text']}{new}")
        blocks.append(f"[{group} 최근 글 - {who}이 다 보는 곳]\n" + ("\n".join(lines) or "- 조용함"))
    return "\n\n".join(blocks)


def _post_group(agent: dict, group: str, text: str, data: dict, agents: list[dict], at: datetime | None = None) -> list[str]:
    """단톡방에 올리고 기록한다(at: 올릴 시각 - 예약함). 이름이 불린 멤버는 받은편지함으로 깨운다.
    반환: 이름이 불린 멤버 (파급 라운드용)."""
    now = at or now_kst()
    header = f"{GROUP_HEADERS.get(group) or '-# 💬 ' + group} · {now.strftime('%H:%M')} · {agent['name']}"
    outbox.schedule(at, "agent", account=agent.get("account", ""), name=agent["name"],
                    text=f"{header}\n{text}", avatar=agent.get("avatar_url", ""),
                    channel_id=_group_channel(group))
    with open(GROUP_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now.isoformat(timespec="minutes"), "group": group, "name": agent["name"],
                            "text": text}, ensure_ascii=False) + "\n")
    novelty.note("단톡방", text, [agent["name"]], at=now)
    mentioned = []
    for other in agents:
        if other is not agent and group in _groups_of(other) and other["name"] in text:
            _push_inbox(data, other["name"], f"{group}에서 {j(agent['name'], '가')} 나를 언급함: {text}", "단톡방")
            mentioned.append(other["name"])
    print(f"[에이전트] {group} {agent['name']}: {text}")
    return mentioned


# ===================================================================== 담당 업무 (실제 서비스 수치 = 실적, kpi.py)
def _has_role(agent: dict) -> bool:
    from . import stewards
    try:
        return agent["name"] in stewards.role_names()
    except Exception:  # noqa: BLE001
        return False


def _work_block(agent: dict) -> str:
    """역할 있는 인물에게만: 지금 서버가 하고 있는 일 (대화에서도 그 일을 열심히 해내는 쪽으로 이야기하게)"""
    if not _has_role(agent):
        return ""
    from . import stewards
    try:
        return stewards.work_block()
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 지금 돌아가는 일 정보 실패: {e}")
        return ""


def _duty_block(agent: dict) -> str:
    from . import stewards
    try:
        steward = stewards.prompt_block(agent["name"])
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 시설 담당 정보 실패: {e}")
        steward = ""
    return "\n\n".join(b for b in (kpi.prompt_block(agent["name"], kpi.posts_of(agent["name"])),
                                    kpi.trade_block(agent), steward) if b)


def _duty_updates(agents: list[dict], roster: list[dict], data: dict, now) -> None:
    """
    자리 배정(교체로 빠진 담당자의 일은 같은 부서 에이전트가 인수인계) -> 오늘 실적 기록 -> 알림.
    누적 지표(입고/출하/문의/연산 처리)는 늘면 담당자 받은편지함에 알리고(깨우지는 않음), 평소의 몇 배가 들어온 날은
    회사 사건(하루 한 번), 저녁까지 한산하면 담당자에게만(하루 한 번). 이상(과부하/창고 포화/멈춘 라인/연산 실패/
    경비 급증)이 생긴 날은 한 번 담당자를 깨운다. LLM 호출 없음 - 수치는 회차 맨 앞에서 MCP로 받아 둔 값.
    """
    posts, changes = kpi.assign(agents, roster)
    for post, old, new in changes:
        if not new:
            continue
        why = f"{j(old, '가')} 쉬러 가서 " if old else ""
        _push_inbox(data, new, f"인수인계: {why}오늘부터 내가 {post['line']} 담당이다 ({post['source']}).", "업무")
        memory.remember(new, f"{why}{post['line']} 일을 내가 맡게 됐다. 이제 그 숫자가 내 실적이다.", 6, [old] if old else [], "업무")
        chronicle.record_event("업무", f"{post['line']} 담당 {old or '공석'} -> {new}", post["company"], [n for n in (old, new) if n])
    kpi.record(now, _desk_staff(data, now))
    today = now.strftime("%Y-%m-%d")
    for name, mine in posts.items():
        st = data.setdefault(name, {})
        seen_all = st.get("duty_seen") or {}
        if "date" in seen_all:  # 예전 형식 (사람당 하나)
            seen_all = {}
        agent = next((a for a in agents if a["name"] == name), {})
        for post in mine:
            x = kpi.reading(post)
            if not x:
                continue
            line = post["line"]
            ds = seen_all.get(post["id"]) or {}
            if ds.get("date") != today:
                ds = {"date": today, "seen": 0, "big": False, "slow": False, "alert": False}
            if x.get("alert") and not ds.get("alert"):
                ds["alert"] = True
                _push_inbox(data, name, f"담당 {line}에 문제 - {x['alert']} ({x['text']})", "업무")
            if post["kind"] == "desk" and x.get("vip", 0) > ds.get("vip", 0):  # 실제 사람이 봇에게 말을 걸었다
                _push_inbox(data, name, f"VIP 손님 문의 {x['vip'] - ds.get('vip', 0)}건이 들어와서 바로 응대함 - {x['text']}",
                            "업무", quiet=True)
                ds["vip"] = x["vip"]
            if post["kind"] != "count":
                seen_all[post["id"]] = ds
                continue
            n, avg = int(x["value"]), x.get("avg")
            if n > ds["seen"]:
                _push_inbox(data, name, f"담당 {line} {post['verb']} {n - ds['seen']}{post['unit']} 늘어남 - {x['text']}",
                            "업무", quiet=True)
                ds["seen"] = n
            big = x.get("saturated") or (avg and n >= max(DUTY_BIG_MIN, avg * DUTY_BIG_RATIO))
            if big and not ds["big"]:
                ds["big"] = True
                company = agent.get("company", "")
                detail = (f"{company.split(' ')[0]} {line}에 오늘 {n}{post['unit']}{'+' if x.get('saturated') else ''}이 몰렸다"
                          + (f" (평소 하루 {avg:g}{post['unit']})" if avg else "") + f". 담당 {name}의 일이 몰렸다.")
                out = world.inject(f"{line} 폭주", detail, [company] if company else [name], agents,
                                   roster, effects={"stress": 0.05}, kind="업무")
                if name not in {w for w, _, _ in out}:
                    out.append((name, detail, "사건"))
                for who, text, kind in out:
                    _push_inbox(data, who, text, kind)
                print(f"[에이전트] 담당 업무 사건: {name} {line} {n}{post['unit']}")
            elif now.hour >= DUTY_SLOW_FROM_HOUR and not ds["slow"] and x.get("pace") == "평소보다 한산함":
                ds["slow"] = True
                _push_inbox(data, name, f"담당 {line}가 오늘 한산하다 - {x['text']}", "업무")
            seen_all[post["id"]] = ds
        st["duty_seen"] = seen_all


def _desk_staff(data: dict, now) -> dict | None:
    """문의 창구 담당자가 지난 한 시간 한 일 (이번 시간 판단은 아직 전이라 가장 최근 판단 - 몇 시간 전 것까지)."""
    name = kpi.holder("orders")
    if not name:
        return None
    d = (data.get(name) or {}).get("decision") or {}
    try:
        fresh = (now - datetime.strptime(d.get("hour", ""), "%Y-%m-%d %H").replace(tzinfo=now.tzinfo)).total_seconds() < 4 * 3600
    except ValueError:
        fresh = False
    lv = life.get(name)
    return {"state": d.get("state", "") if fresh else "", "energy": lv.get("energy", 0.6), "stress": lv.get("stress", 0.4)}


ARCADE_NAME = f"🎰 {arcade.PLACE}"


def _arcade_manager(by_name: dict, player: str, now) -> dict | None:
    """지금 가게를 보고 있는 오락기 주인 (실적 자리 담당 - 처음엔 주재인). 손님 본인이거나 자는 중이면 None."""
    name = kpi.holder("arcade") or arcade.MANAGER
    m = by_name.get(name)
    if not m or name == player or _asleep(m, now.hour):
        return None
    return m


def _arcade_comment(manager: dict, player: str, r: dict, now) -> dict | None:
    """주인이 손님의 한 판을 보고 한마디 (LLM 1회). {"say", "cut_off", "group_post"}."""
    st = arcade.today_stats(now)
    mine = int((st.get("by") or {}).get(player, 0))
    sign = "+" if r["change"] >= 0 else ""
    user = (
        "\n\n".join(b for b in (
            f"[지금] {now.strftime('%H:%M')}, 내 가게(솥뚜껑 주점) 구석의 내기 판 앞.",
            life.prompt_block(manager["name"]),
            memory.prompt_block(manager["name"], [player], k=3),
        ) if b) + "\n\n"
        f"단골 {j(player, '이')} 방금 {r['game']}에 {r['bet']:,}원을 걸어서 {sign}{r['change']:,}원 "
        f"(오늘 이 손님 손익 {mine:+,}원, 오늘 가게 매출 {int(st.get('revenue', 0)):+,}원).\n"
        f"결과: {r['result'].splitlines()[0]}\n\n"
        f"{manager['name']}로서 이 손님에게 한마디 해라 (1문장, 가게 주인으로서 - 축하든 위로든 놀림이든 성격대로). "
        "오늘 너무 많이 잃었거나 계속 잃는 손님이면 오늘은 그만하라고 하고 cut_off를 true로 (가게 주인으로서 말린다). "
        f"손님이 크게 땄으면(20만 원 이상) 사내 단톡방에 알릴 글을 group_post에, 아니면 null.\n" + _voice(manager, player)
        + '\n반드시 JSON으로만 응답:\n{"say": "한마디", "cut_off": true/false, "group_post": null 또는 "단톡방 글(1문장)"}'
    )
    out = llm_json(_system(manager), user, temperature=0.9, timeout=DECIDE_TIMEOUT_SEC,
                   tag=f"내기 판 주인 {manager['name']}", agent=manager["name"])
    if not out or not str(out.get("say") or "").strip():
        return None
    gp = str(out.get("group_post") or "").strip()
    return {"say": str(out["say"]).strip()[:200], "cut_off": bool(out.get("cut_off")),
            "group_post": gp[:200] if gp and abs(r["change"]) >= arcade.BIG else ""}


def _handle_arcade(decisions: dict, by_name: dict, data: dict, now, hk: str, triggers: dict) -> None:
    """game을 고른 사람이 개인시간이면 한 판 한다: 친 명령(그 사람) -> 결과(오락기) -> 주인 한마디를 채널에 올리고,
    크게 따거나 잃으면 반응 거리. 주인은 너무 잃는 손님을 오늘 그만 받을 수 있고, 대박은 사내 단톡방에 알린다."""
    for name, d in decisions.items():
        g = d.get("game")
        if not g or d.get("game_done") or d.get("state") != "개인시간" or name not in by_name:
            continue
        d["game_done"] = True
        data.setdefault(name, {}).setdefault("decision", d)["game_done"] = True
        r = arcade.play(name, g, now)
        if not r:
            continue
        t = outbox.slot(now, 20, 55, random.Random(f"{hk}|arcade|{name}"))
        _post(by_name[name], f"-# 🎰 {arcade.PLACE} · {t.strftime('%H:%M')} · {name}\n{r['command']}", at=t)
        outbox.schedule(t + timedelta(seconds=4), "agent", account="", name=ARCADE_NAME,
                        text=f"-# 🎰 {name}의 {r['game']}\n{r['result']}", avatar="")
        sign = "+" if r["change"] >= 0 else ""
        note = f"{arcade.PLACE}에서 {r['game']}에 {r['bet']:,}원 걸어서 {sign}{r['change']:,}원 (지금 {r['money']:,}원)"
        _push_inbox(data, name, note, "오락", quiet=True)
        chronicle.record_event("오락", f"{name} {r['game']} {sign}{r['change']:,}원", note, [name], private=True)
        if abs(r["change"]) >= arcade.BIG:
            _add_trigger(triggers, name, f"방금 {note}", f"오락:{name}")
        m = _arcade_manager(by_name, name, now)
        c = _arcade_comment(m, name, r, now) if m else None
        if not c:
            continue
        t2 = t + timedelta(seconds=25)
        _post(m, f"-# 🎰 {arcade.PLACE} · {t2.strftime('%H:%M')} · {m['name']} → {name}\n{c['say']}", at=t2)
        _push_inbox(data, name, f"{m['name']}(내기 판 주인)이 한마디: {c['say']}", "오락", quiet=True)
        if c["cut_off"]:
            arcade.cut_off(name, now)
            _push_inbox(data, name, f"{m['name']}이 오늘은 내기 그만하라고 해서 더 못 한다", "오락", quiet=True)
            print(f"[오락실] {m['name']}이 {name}에게 오늘은 그만 - {c['say']}")
        if c["group_post"] and TOWN_GROUP in (m.get("groups") or []):
            _post_group(m, TOWN_GROUP, c["group_post"], data, list(by_name.values()), at=t2 + timedelta(seconds=60))
        if abs(r["change"]) >= arcade.BIG:
            memory.remember(m["name"], f"내 가게 내기 판에서 {j(name, '이')} {abs(r['change']):,}원을 "
                                       f"{'땄다' if r['change'] > 0 else '잃었다'}", 5, [name], "가게")


DECOR_NAME = "🛡️ 사옥 설비 배치"


def _handle_decor(decisions: dict, by_name: dict, data: dict, now, hk: str, triggers: dict) -> None:
    """사옥 설비 배치 판 (decor.py): 하루 한 번 닳기/기금, 고른 사람의 배치를 판에 반영해 채널에 올리고, 저녁엔 판 그림."""
    decor.daily(now, signals.weather_text(), inject=lambda t, d, title: inject_event(t, d, title))
    for name, d in decisions.items():
        dc = d.get("decor")
        if not dc or d.get("decor_done") or d.get("state") == "자는 중" or name not in by_name:
            continue
        d["decor_done"] = True
        data.setdefault(name, {}).setdefault("decision", d)["decor_done"] = True
        r = decor.act(name, dc, now)
        if not r:
            continue
        t = outbox.slot(now, 15, 50, random.Random(f"{hk}|decor|{name}"))
        money = f"설비 기금 -{r['cost']:,}원" + (f", 품삯 {r['wage']:,}원" if r["wage"] else "") + f" (남은 기금 {r['fund']:,}원)"
        _post(by_name[name], f"-# {DECOR_NAME} · {t.strftime('%H:%M')} · {name}\n{r['text']}" + (f" - {dc['why']}" if dc.get("why") else "")
              + f"\n-# {money}", at=t)
        if r["wage"]:
            life.give_money(name, r["wage"], f"설비 품삯 ({r['item']})")
        if r["do"] in ("place", "repair"):
            levels.gain({name: levels.DECOR_XP})
        memory.remember(name, f"사옥 설비 배치: {r['text']}", 5, [], "방어")
        chronicle.record_event("방어", f"{name}: {r['text']}", money, [name])
        novelty.note("사건", f"사옥 설비 배치 {r['text']}", [name], at=t)
        _add_trigger(triggers, name, f"방금 거리에서 {r['text']}", f"방어:{name}")
        if r["do"] == "remove":  # 건물주가 치우면 거리가 안다 (반발/민원거리)
            inject_event([world.TOWN], f"{name}이(가) {r['text']}.", f"{r['near']} 근처 {r['item']} 철거")
    if decor.should_render(now):
        path = decor.render(now, decor.people_from_states(characters.load_states(), names()))
        if path:
            outbox.schedule(outbox.slot(now, 52, 55, random.Random(f"{hk}|decorpng")) if outbox.paced() else None,
                            "file", path=path, name=DECOR_NAME, text=f"-# 🛡️ {now:%m/%d} 오늘의 사옥 설비 배치 판")
            decor.mark_rendered(now)


STOCK_APP = "📈 증권 앱"
FORTUNE_NAME = "🔮 오늘의 운세"


def _handle_hobbies(decisions: dict, by_name: dict, data: dict, now, hk: str, triggers: dict) -> None:
    """판단에서 고른 /주식 /그림 /개미소리를 실제로 하고, 아침엔 몇 명이 /운세를 친다. 친 명령은 그 사람 이름으로,
    결과는 봇(증권 앱/운세/그림/개미 짤)으로 차례대로 올린다."""
    for name, d in decisions.items():
        a = by_name.get(name)
        if not a or d.get("hobby_done"):
            continue
        d["hobby_done"] = True
        data.setdefault(name, {}).setdefault("decision", d)["hobby_done"] = True
        rnd = random.Random(f"{hk}|hobby|{name}")
        if d.get("stock") and d.get("state") != "자는 중":
            r = hobbies.trade(name, d["stock"], now)
            if r:
                t = outbox.slot(now, 8, 50, rnd)
                _post(a, f"-# 📈 주식 · {t.strftime('%H:%M')} · {name}\n{r['command']}", at=t)
                outbox.schedule(t + timedelta(seconds=3), "agent", account="", name=STOCK_APP,
                                text=f"-# 📈 {name}의 주문\n{r['result']}", avatar="")
                _push_inbox(data, name, f"주식 {r['result']}", "주식", quiet=True)
                chronicle.record_event("주식", f"{name} {r['command']}", r["result"], [name], private=True)
                if abs(r["change"]) >= hobbies.BIG_MOVE:
                    memory.remember(name, f"주식으로 {abs(r['change']):,}원을 {'벌었다' if r['change'] > 0 else '잃었다'}",
                                    7, [], "주식")
                    _add_trigger(triggers, name, f"방금 {r['result']}", f"주식:{name}")
        if d.get("drawing") and name in hobbies.ARTISTS and hobbies.use(now, "draw", name):
            g = d["drawing"]
            t = outbox.slot(now, 15, 45, rnd)
            _post(a, f"-# 🎨 그림 · {t.strftime('%H:%M')} · {name}\n/그림 {g['prompt'][:80]}", at=t)
            outbox.schedule(t + timedelta(seconds=5), "draw", name=name, prompt=hobbies.clean_prompt(g["prompt"]),
                            text=f"-# 🎨 {name}의 그림 · {t.strftime('%H:%M')}\n**{g['title']}**", channel_id=0)
            memory.remember(name, f"'{g['title']}'을(를) 그려서 올렸다", 5, [], "그림")
            novelty.note("단톡방", f"{name}의 그림 {g['title']}", [name], at=t)
            _add_trigger(triggers, name, f"방금 그림 '{g['title']}'을 그려 올렸다", f"그림:{name}")
            print(f"[그림] {name}: {g['title']}")
        if d.get("ant_voice") and a.get("company") in hobbies.OFFICE and hobbies.use(now, "ant", name):
            text = d["ant_voice"]
            ch = 0  # 채널 통일 - 에이전트 대화 채널
            t = outbox.slot(now, 10, 50, rnd)
            outbox.schedule(t, "agent", account=a.get("account", ""), name=name, avatar=a.get("avatar_url", ""),
                            text=f"-# 🐜 개미소리 · {t.strftime('%H:%M')} · {name}\n/개미소리 {text}", channel_id=ch)
            outbox.schedule(t + timedelta(seconds=4), "ant", name=name, text=text,
                            caption=f"-# 🐜 {name}의 외침", channel_id=ch)
            print(f"[개미소리] {name}: {text}")
    for a, text in hobbies.fortune_posts(list(by_name.values()), now):
        z = hobbies.zodiac(a)
        t = outbox.slot(now, 5, 25, random.Random(f"{hk}|fortune|{a['name']}"))
        _post(a, f"-# 🔮 운세 · {t.strftime('%H:%M')} · {a['name']}\n/운세 {z}띠", at=t)
        outbox.schedule(t + timedelta(seconds=3), "agent", account="", name=FORTUNE_NAME,
                        text=f"-# 🔮 {z}띠 오늘의 운세\n{text}", avatar="")
    for name, delta in hobbies.daily_moods(now):
        if name in by_name and abs(delta) >= 50_000:
            _push_inbox(data, name, f"오늘 장 마감 - 내 주식 평가손익 {delta:+,}원", "주식", quiet=abs(delta) < hobbies.BIG_MOVE)
            if abs(delta) >= hobbies.BIG_MOVE:
                memory.remember(name, f"주식이 하루에 {delta:+,}원 움직였다", 6, [], "주식")
                _add_trigger(triggers, name, f"오늘 내 주식이 {delta:+,}원", f"주식장:{name}")


# ===================================================================== 명단 (관리자 조회 /포링푸드명단)
COMPANY_LABEL = dict(worldcfg.LABEL)


def staff_overview(company_filter: str = "") -> list[str]:
    """지금 스스로 사는 인물들의 소속/자리/맡은 일/고정 여부/지금 하는 일을 소속별로. 반환: 디스코드 메시지 조각들."""
    ags = load_agents()
    roster = characters.load_roster()
    now = now_kst()
    h = handover._load()
    since = (now - timedelta(days=handover.SHOW_DAYS)).strftime("%Y-%m-%d")
    company_filter = {"시설관리팀": "거리", "관리실": "거리", "거리": "거리", "카페": "영상콘텐츠팀", "영상팀": "영상콘텐츠팀", "극장": "영상콘텐츠팀", "도서관": "편집국", "책방": "편집국"}.get(
        company_filter, company_filter)
    groups: dict[str, list[str]] = {}
    for a in ags:
        company = a.get("company", "")
        label = COMPANY_LABEL.get(company, company or "기타")
        if company_filter and company_filter not in label and company_filter not in company:
            continue
        c = next((r for r in roster if r["name"] == a["name"]), {})
        seat = " ".join(x for x in (c.get("dept", ""), c.get("job") or c.get("rank", "")) if x)
        tags = []
        if a.get("account"):
            tags.append("🔒계정")
        if a.get("role"):
            tags.append(f"🔒{a['role']}")
        if villains.is_villain(a):
            tags.append("😈빌런")
        elif a.get("fixed"):
            tags.append("🔒고정")
        if rotation.is_promoted(a["name"]):
            tags.append("🔄교체로 나섬")
        jobs = [p["line"] for p in kpi.posts_of(a["name"])]
        if a["name"] in hobbies.ARTISTS:
            jobs.append("화가(/그림)")
        line = f"• **{a['name']}** `{levels.tag(a['name'])}`" + (f" - {seat}" if seat else "") + (f" {' '.join(tags)}" if tags else "")
        if jobs:
            line += f"\n  　맡은 일: {', '.join(jobs)}"
        n = (h.get("notes") or {}).get(a["name"])
        if n and n.get("date", "") >= since:
            line += f"\n  　인수인계: {n['date'][5:].replace('-', '/')} 전임 {n['from']}"
        d = active(a["name"])
        if d:
            line += f"\n  　지금: {d.get('location', '')}에서 {d.get('activity', '')} ({d.get('state', '')})"
        groups.setdefault(label, []).append(line)
    if not groups:
        return ["해당하는 소속에 지금 스스로 사는 사람이 없어요."]
    pages = [f"👥 **{worldcfg.STREET} 명단** ({now:%m/%d %H:%M}, {sum(len(v) for v in groups.values())}명)"]
    for label in sorted(groups, key=lambda x: list(COMPANY_LABEL.values()).index(x) if x in COMPANY_LABEL.values() else 99):
        block = f"\n**{label}** ({len(groups[label])}명)\n" + "\n".join(groups[label])
        if len(pages[-1]) + len(block) > 1900:
            pages.append(block.lstrip("\n"))
        else:
            pages[-1] += "\n" + block
    recent = [x for x in (h.get("log") or []) if x.get("date", "") >= since][-5:]
    if recent:
        tail = "\n**🔄 최근 교체** (사람은 바뀌어도 자리는 그대로)\n" + "\n".join(
            f"• {x['date'][5:].replace('-', '/')} {x.get('seat') or x.get('company', '')}: {x['out']} → {x['in']}" for x in recent)
        if len(pages[-1]) + len(tail) > 1900:
            pages.append(tail.lstrip("\n"))
        else:
            pages[-1] += "\n" + tail
    return pages


def _kpi_announcer(company: str, agents: list[dict], roster: list[dict]) -> dict | None:
    """실적 발표할 사람: 그 소속 에이전트 중 사장, 없으면 부장 (운영 먼저), 없으면 아무 에이전트."""
    rank = {c["name"]: c for c in roster}
    mine = [a for a in agents if a.get("company") == company]
    heads = [a for a in mine if (rank.get(a["name"]) or {}).get("rank") in ("사장", "부장")]
    heads.sort(key=lambda a: ((rank.get(a["name"]) or {}).get("rank") != "사장",
                              (rank.get(a["name"]) or {}).get("dept") != "운영", a["name"]))
    return (heads or mine or [None])[0]


def _kpi_reviews(agents: list[dict], roster: list[dict], data: dict, now) -> None:
    """[월요일 아침] 지난주 실적 순위 발표 + 상벌, [매달 1일] 지난달 공로자 칭호."""
    by_name = {a["name"]: a for a in agents}
    if kpi.weekly_due(now):
        res = kpi.weekly(now)
        for company, rows in res["companies"].items():
            short = company.split(" ")[0]
            if len(rows) < 2:  # 겨룰 사람이 없으면 본인에게만
                for name, x in rows:
                    _push_inbox(data, name, f"지난주({res['label']}) 내 {', '.join(x['posts'])} 실적 {x['score']}점 (평소=100)", "업무")
                continue
            top, bottom = rows[0][0], rows[-1][0]
            board = "\n".join(f"{i}. {n} - {', '.join(x['posts'])} {x['score']}점" for i, (n, x) in enumerate(rows, 1))
            for i, (name, x) in enumerate(rows, 1):
                _push_inbox(data, name, f"지난주({res['label']}) {short} 실적 {len(rows)}명 중 {i}등 - {x['score']}점 (평소=100)", "업무")
            life.apply_changes(top, {"happiness": 0.1, "confidence": 0.1, "job_satisfaction": 0.08}, f"주간 실적 1등 ({res['label']})")
            life.give_money(top, kpi.WEEKLY_BONUS, f"주간 실적 1등 보너스 {kpi.WEEKLY_BONUS:,}원")
            life.apply_changes(bottom, {"stress": 0.1, "confidence": -0.05}, f"주간 실적 꼴찌 ({res['label']})")
            memory.remember(top, f"지난주({res['label']}) {short} 실적 1등 - 보너스 {kpi.WEEKLY_BONUS:,}원을 받았다.", 7, [], "실적")
            memory.remember(bottom, f"지난주({res['label']}) {short} 실적 꼴찌였다. 이번 주엔 만회해야 한다.", 6, [], "실적")
            chronicle.record_event("실적", f"{short} 주간 실적 1등 {top}", f"{res['label']}\n{board}", [n for n, _ in rows])
            announcer = _kpi_announcer(company, agents, roster)
            group = _shop_group(company)
            if not group or not announcer or not _group_channel(group):
                continue
            out = llm_json(
                _system(announcer),
                f"[지금] 월요일 아침, {group}\n[지난주({res['label']}) 실적 순위 - 실제 서비스 수치로 매긴 점수, 평소=100]\n{board}\n\n"
                f"기관 책임자로서 단톡방에 주간 실적을 발표하라. 1등 {j(top, '을')} 칭찬하고 보너스 {kpi.WEEKLY_BONUS:,}원을 알리고, "
                f"꼴찌 {bottom}에게는 내 성격대로 한마디 한다. 순위와 점수는 위 그대로 쓴다. 3~6줄.\n"
                '반드시 JSON으로만 응답: {"text": "단톡방에 올릴 글"}',
                temperature=0.8, timeout=DECIDE_TIMEOUT_SEC, tag=f"주간 실적 {announcer['name']}", smart=True)
            text = str((out or {}).get("text") or "").strip() if isinstance(out, dict) else ""
            if not text:
                text = (f"📊 지난주({res['label']}) 실적 발표합니다.\n{board}\n"
                        f"1등 {j(top, '은')} 보너스 {kpi.WEEKLY_BONUS:,}원! {bottom} 씨는 이번 주 분발합시다.")
            _post_group(announcer, group, text[:1500], data, agents)
    if kpi.monthly_due(now):
        res = kpi.monthly(now)
        for company, (name, x) in res["winners"].items():
            short = company.split(" ")[0]
            title = f"{res['label']}의 공로자"
            life.give_money(name, kpi.MONTHLY_BONUS, f"{title} 상여 {kpi.MONTHLY_BONUS:,}원")
            life.apply_changes(name, {"happiness": 0.12, "confidence": 0.12, "job_satisfaction": 0.1}, title)
            memory.remember(name, f"{short} {title}로 뽑혔다 ({', '.join(x['posts'])}, 평균 {x['score']}점). 상여 {kpi.MONTHLY_BONUS:,}원.",
                            8, [], "실적", permanent=True)
            chronicle.record_event("실적", f"{short} {title} {name}", f"{', '.join(x['posts'])} 평균 {x['score']}점", [name])
            for a in agents:
                if a.get("company") == company and a["name"] != name:
                    _push_inbox(data, a["name"], f"{short} {title}: {name} ({', '.join(x['posts'])} 평균 {x['score']}점)", "소식", quiet=True)
            announcer = _kpi_announcer(company, agents, roster)
            group = _shop_group(company)
            if group and announcer and _group_channel(group) and name in by_name:
                _post_group(announcer, group, f"🏅 {title}: **{name}** 씨! {', '.join(x['posts'])} 평균 {x['score']}점. "
                                                   f"상여 {kpi.MONTHLY_BONUS:,}원 나갑니다. 다들 박수!", data, agents)


# ===================================================================== 지각
def _kakao_digest(agent: dict, since: str) -> tuple[list[str], str]:
    """애순이처럼 카톡에서 실제 사람과 대화하는 에이전트: 지난 회차 이후 그 대화들 (방별 최근 줄)."""
    if agent["name"] != "애순이" or not os.path.exists(DISCORD_BOT_V2_DB_PATH):
        return [], since
    now_iso = now_kst().isoformat()
    since = since or (now_kst() - timedelta(hours=1)).isoformat()  # 처음엔 지난 1시간
    try:
        conn = sqlite3.connect(f"file:{DISCORD_BOT_V2_DB_PATH}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT conversation_key, display_name, direction, text FROM messages "
                "WHERE ts > ? AND ts <= ? AND conversation_key IN ("
                "  SELECT DISTINCT conversation_key FROM messages WHERE direction='out' AND display_name=? AND ts > ?) "
                "ORDER BY ts DESC LIMIT 30",
                (since, now_iso, agent["name"], since),
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 카톡 대화 읽기 실패: {e}")
        return [], since
    lines = []
    for _key, who, direction, text in reversed(rows):
        speaker = "나" if direction == "out" else (who or "누군가")
        lines.append(f"{speaker}: {str(text).strip()[:120]}")
    return lines, now_iso


def _situation(agent: dict, routine_hint: str, inbox: list[dict]) -> str:
    """기억 의미 검색용 지금 상황 한 덩어리: 새로 알게 된 일 + 평소 이 시간 루틴 (사람 이름은 키워드 검색이 맡는다)."""
    news = " / ".join(m["text"] for m in inbox[-6:])
    return f"{news} {routine_hint or agent.get('routine', '')}".strip()


def _perception(agent: dict, st: dict, routine_hint: str, kakao: list[str], others: list[dict]) -> str:
    now = now_kst()
    name = agent["name"]
    inbox = st.get("inbox", [])
    inbox_lines = [f"- [{m['kind']}] {m['at'][11:16]} {m['text']}" for m in inbox]
    terms = [o["name"] for o in others] + [w for m in inbox for w in m["text"].split()[:6]]
    recent = [f"- {d['hour'][11:]}시: {d.get('location', '')}에서 {d.get('activity', '')} ({d.get('thought', '')})"
              for d in st.get("log", [])[-4:]]
    others_line = ", ".join(f"{o['name']}({o.get('company', '')})" for o in others) or "없음"
    parts = [
        f"[지금] {now.strftime('%Y-%m-%d %H:%M')} ({'월화수목금토일'[now.weekday()]}요일)",
        f"[평소 이 시간 루틴] {routine_hint or agent.get('routine', '')}",
        life.prompt_block(name),
        _duty_block(agent),
        memory.prompt_block(name, terms, k=5, query=_situation(agent, routine_hint, inbox)),
        "[받은 소식/메시지 - 지난번 이후 새로 알게 된 것]\n" + ("\n".join(inbox_lines) or "- 없음"),
    ]
    if kakao:
        parts.append("[메신저로 바깥 사람들과 실제로 나눈 대화 - 내가 직접 한 대화다]\n" + "\n".join(kakao[-20:]))
    parts.append(_group_block(agent, st))
    parts.append(projects.prompt_block(name))
    props = [t for t in chronicle.pending_proposals() if agent["name"] in t["proposal"]["members"]]
    if props:
        parts.append("[모임 제안 - 내가 낄 수 있는 모임]\n" + "\n".join(
            f"- {t['proposal']['by']}: '{t['title']}' - {t['proposal']['why']} (오늘 {t['proposal']['hour']}시, "
            f"찬성: {', '.join(t['proposal']['supporters'])}"
            + (" - 나도 찬성함" if agent["name"] in t["proposal"]["supporters"] else "") + ")" for t in props))
    parts += [
        chronicle.prompt_block(agent.get("company", "")),
        villains.prompt_block(name, agent),
        handover.prompt_block(name, agent.get("company", ""), now),
        news.prompt_block(agent, now),
        plex_watch.prompt_block(now),
        facilities.prompt_block(),
        street_mail.prompt_block(now),
        decor.prompt_block(now),
        raids.prompt_block(now),
        levels.prompt_block(name),
        book_watch.prompt_block(agent.get("company", ""), now),
        hobbies.prompt_block(agent, now),
        novelty.worn_out(name, now),
        "[최근 내 행동]\n" + ("\n".join(recent) or "- 없음"),
        f"[연락할 수 있는 사람(스스로 사는 사람들)] {others_line}",
        signals.format_block(signals.for_company(signals.collect(include_factory=False), agent.get("company", ""))),
    ]
    return "\n\n".join(p for p in parts if p)


def _system(agent: dict) -> str:
    return (
        f"너는 '{agent['name']}'이다. 서울 변두리 출판사 거리에서 실제로 살아가는 사람이며, 지금 이 순간 무엇을 할지 "
        "스스로 정한다. 너는 미래를 모른다 - 오늘 무슨 일이 생길지는 겪어 봐야 안다.\n"
        f"{worldcfg.WORLD_RULE}\n"
        f"[나] {agent.get('profile', '')}\n[말투] {agent.get('speech', '')}\n"
        "[연기 원칙]\n"
        "- 너는 착하고 무난한 AI가 아니라 이 사람 자체다. 성격의 좋은 면만이 아니라 약점, 고집, 욕심, 질투, 귀찮음, "
        "말버릇까지 그대로 드러내라. 모두가 서로 친절하고 맞장구치는 대화는 가짜다.\n"
        "- 말할 때는 [말투]를 그대로 쓴다 - 사투리, 반말/존댓말, 입버릇, 말끝, 감탄사까지. 표준어 존댓말로 다듬거나 "
        "상담원처럼 공손하게 바꾸지 마라. 설명하거나 요약하는 말투도 금지.\n"
        "- 무엇을 하고 누구에게 연락하고 어떤 편을 들지도 이 사람의 성격과 처지대로 고른다.\n"
        "평소 루틴을 따르는 게 기본이지만, 지금 상태(피곤함/스트레스/설렘 등)와 새로 알게 된 일에 따라 "
        "충분히 벗어날 수 있다. 사람처럼 일관되게, 그러나 기계처럼 똑같지 않게 행동해라.\n"
        + _knowledge_rule(agent)
        + villains.system_block(agent)
    )


def _knowledge_rule(agent: dict) -> str:
    """정보 칸막이 - 다른 가게 안의 일은 모른다 (거리 사람이 편집국/영상팀 안의 매출/수치 다툼을 들먹이는 건 넌센스)."""
    company = agent.get("company", "")
    mine = company.split(" (")[0] if company in chronicle.OFFICES else ""
    others = [c.split(" (")[0] for c in chronicle.OFFICES if c != company]
    return (
        "[아는 것의 한계]\n"
        f"- {'나는 ' + mine + ' 사람이다. ' if mine else '나는 ' + ' / '.join(others) + ' 사람이 아니다. '}"
        f"{', '.join(others)} 같은 다른 기관 안의 일(매출, 실적, 인사, 장부 숫자, 안에서의 다툼과 소문)은 모른다 - "
        "내가 직접 겪었거나, 그 기관 사람에게 직접 들었거나, 받은 소식에 있는 것만 안다. "
        "거리 일(서버실, 서버, 장애 비상, 지하 물류창고, 관리비)은 거리 사람 모두가 안다.\n"
        "- 모르는 남의 기관 일을 아는 척하거나, 그걸로 따지거나 협박하지 마라. 다른 기관 사람과는 그 사람과 나 사이의 일"
        "(거리 일, 서버실 일, 이웃, 취미, 뉴스 소문)로 얘기한다.\n"
    )


def _voice(agent: dict, other: str = "") -> str:
    """말하는 프롬프트 맨 끝에 붙이는 말투 다짐 - 긴 지각 뒤에서 성격/말투가 묻히지 않게 (LLM은 끝에 있는 지시를 더 따른다)."""
    target = f" 상대가 {other}이니 나와 {other}의 관계(나이/직급/친한 정도)에 맞는 반말/존댓말로." if other else ""
    return (f"[말투 지키기] 나는 {agent['name']}: {agent.get('speech', '')}{target} "
            "무난한 표준어 존댓말이나 착한 AI 말투로 바꾸지 말고, 내 성격(약점/고집/속마음 포함)이 말에 묻어나게.")


# ===================================================================== 판단
def _parse_group_post(raw, groups: list[str]) -> dict | None:
    """{"group", "text"} 또는 그냥 글(첫 단톡방으로). 멤버가 아닌 단톡방이면 버린다."""
    if not groups or not raw:
        return None
    if isinstance(raw, str):
        raw = {"group": groups[0], "text": raw}
    if not isinstance(raw, dict):
        return None
    group = raw.get("group") if raw.get("group") in groups else groups[0]
    text = str(raw.get("text") or "").strip()[:300]
    return {"group": group, "text": text} if text else None


def _decide(agent: dict, st: dict, routine_hint: str, kakao: list[str], others: list[dict]) -> dict | None:
    other_names = [o["name"] for o in others]
    groups = _groups_of(agent)
    group_rule = (
        f"- 단톡방({', '.join(groups)})은 멤버들이 다 보는 곳이다. 공지/질문/가벼운 잡담/누가 부른 것에 대한 답이 있으면 "
        "group_post에 써라. 개인적인 비밀이나 남의 험담은 쓰지 마라(다 본다). 할 말이 없으면 null - 매번 쓰지 마라.\n"
        if groups else ""
    )
    group_spec = (f', "group_post": null 또는 {{"group": "{"|".join(groups)}", "text": "단톡방에 올릴 말(1~2문장)"}}'
                  if groups else "")
    scopes = _meeting_scopes(agent)
    pending = [t for t in chronicle.pending_proposals() if agent["name"] in t["proposal"]["members"]
               and agent["name"] not in t["proposal"]["supporters"]]
    meeting_rule = (
        "- 여러 사람이 모여서 정해야 할 공동의 일(아직 끝나지 않은 일, 의견이 갈리는 문제, 거리/우리 기관/서버실에 닥친 일)이 있고 "
        "내가 나설 만한 성격/처지라면 meeting으로 모임을 제안할 수 있다. 정말 필요할 때만 - 대부분은 null.\n"
        + ("- 누가 제안한 모임에 참석/찬성하고 싶으면 meeting_support에 그 주제를 그대로 써라 (내키지 않으면 null).\n"
           if pending else "")
    ) if scopes else ""
    if TOWN_GROUP in (agent.get("groups") or []):
        meeting_rule += (
            "- 나도 이 거리 주민이다. 거리를 더 살기 좋은 곳으로 만들 작은 일(이웃 챙기기, 불편한 점 고치기, 같이 할 행사나 "
            "거리 방어 아이디어, 이미 정해진 일 실천하기)이 떠오르면 행동/단톡방 글/연락/모임 제안으로 옮겨도 된다. 억지로는 말고.\n")
    if agent.get("role") == "번영회장":
        meeting_rule += (
            "- 나는 번영회장이다. 아직 끝나지 않은 거리 일이나 주민들 사이에서 나온 불편/아이디어를 챙겨서, 필요하면 모임을 열어 "
            "의견을 모으고, 정해진 일은 실제로 되도록 챙긴다.\n")
    my_projects = [p for p in projects.active() if projects.open_to(p, agent["name"])]
    if my_projects:
        meeting_rule += ("- 진행 중인 거리 프로젝트에 이번 시간 실제로 손을 보탰으면(맡은 일, 도울 일, 지나가다 거든 일) "
                         "project_work에 써라. 안 했으면 null - 지어내지 마라.\n")
    meeting_spec = (
        (f', "meeting": null 또는 {{"topic": "모임 주제", "why": "왜 모여야 하는지 한 줄", '
         f'"scope": "{"|".join(scopes)}", "hour": 오늘 모일 시각(정수, 보통 저녁 19~21)}}')
        + (', "meeting_support": null 또는 "찬성하는 모임 주제"' if pending else "")
    ) if scopes else ""
    if my_projects:
        meeting_spec += (f', "project_work": null 또는 {{"project": "{"|".join(p["title"] for p in my_projects)}", '
                         '"did": "이번 시간에 실제로 한 일 한 줄"}')
    arcade_rule = arcade.prompt_rule(agent["name"])
    meeting_spec += arcade.SPEC if arcade_rule else ""
    decor_rule = decor.prompt_rule(agent["name"])   # 설비 배치 (놓을 수 있는 인물만)
    arcade_rule += decor_rule
    meeting_spec += decor.SPEC if decor_rule else ""
    hobby_rule, hobby_spec = hobbies.rules_and_spec(agent)  # /주식 /그림 /개미소리
    arcade_rule += hobby_rule
    meeting_spec += hobby_spec
    user = (
        _perception(agent, st, routine_hint, kakao, others) + "\n\n"
        "이번 한 시간 동안 무엇을 할지 정해라.\n"
        "- 다른 사람에게 연락할 이유가 있으면(전할 말, 걱정, 반가움, 부탁, 그냥 수다) contact를 써라. "
        "억지로 매번 연락하지는 마라. 같은 장소에 있을 법하면 how를 '직접', 아니면 '메신저'.\n"
        "- 받은 통신이나 소식으로 마음이 바뀌었으면 state_change에, 오래 기억할 일이면 memory에 적어라.\n"
        + ("- 일 이야기(연락·단톡방)는 [지금 돌아가는 일]을 최대한 열심히 해내는 쪽으로 해라 - 진행 상황, 막힌 곳, 서로 돕기. "
           "서버 부하 단계 이야기만 되풀이하지 마라.\n" if _has_role(agent) else "")
        + group_rule + meeting_rule + arcade_rule
        + "- contact의 opening과 group_post의 text는 내가 실제로 하는 말이다. " + _voice(agent) + "\n"
        "반드시 JSON으로만 응답:\n"
        '{"location": "지금 있는 곳", "activity": "하는 일(짧게)", '
        f'"state": "{"|".join(VALID_STATES)} 중 하나", '
        '"thought": "지금 속마음 1~2문장", "plan": "다음에 할 일 한 줄", '
        f'"contact": null 또는 {{"to": "{"|".join(other_names) or "이름"}", "how": "메신저|직접", "opening": "첫 마디"}}{group_spec}{meeting_spec}, '
        f"{life.FEEDBACK_SPEC}, {memory.FEEDBACK_SPEC}}}"
    )
    out = llm_json(_system(agent), user, temperature=0.85, timeout=DECIDE_TIMEOUT_SEC, tag=f"에이전트 {agent['name']}", agent=agent["name"])
    if not out:
        return None
    location = str(out.get("location") or "").strip()[:40]
    activity = str(out.get("activity") or "").strip()[:60]
    state = out.get("state") if out.get("state") in VALID_STATES else None
    if not (location and activity and state):
        print(f"[경고] 에이전트 {agent['name']} 판단 형식이 이상해서 이번 시간은 루틴대로: {out!r:.200}")
        return None
    contact = out.get("contact")
    if not (isinstance(contact, dict) and contact.get("to") in other_names and str(contact.get("opening") or "").strip()):
        contact = None
    return {
        "location": location, "activity": activity, "state": state,
        "thought": str(out.get("thought") or "").strip()[:200],
        "plan": str(out.get("plan") or "").strip()[:120],
        "contact": contact, "raw": out,
        "group_post": _parse_group_post(out.get("group_post"), groups),
        "meeting": _parse_meeting(out.get("meeting"), scopes),
        "meeting_support": str(out.get("meeting_support") or "").strip()[:80] if pending else "",
        "project_work": _parse_project_work(out.get("project_work"), my_projects),
        "game": arcade.parse(out.get("game")) if "game" in meeting_spec else None,
        "decor": decor.parse(out.get("decor"), agent["name"]) if decor_rule else None,
        **(hobbies.parse(out, agent) if hobby_spec else {}),
    }


def _run_lanes(items: list, name_of, fn) -> list:
    """items를 fn으로 동시에 처리 (이름의 인물 전용 모델 여부로 레인을 나눠 각자 DECIDE_PARALLEL[_OWN]명씩). 순서 유지."""
    from concurrent.futures import ThreadPoolExecutor
    lanes = {True: [], False: []}
    for i, it in enumerate(items):
        lanes[bool(agent_model(name_of(it)))].append(i)
    results: list = [None] * len(items)
    pools = {own: ThreadPoolExecutor(max(1, DECIDE_PARALLEL_OWN if own else DECIDE_PARALLEL)) for own in lanes if lanes[own]}
    try:
        futures = {i: pools[own].submit(fn, items[i]) for own, idx in lanes.items() for i in idx}
        for i, f in futures.items():
            results[i] = f.result()
    finally:
        for pool in pools.values():
            pool.shutdown(wait=True)
    return results


# ===================================================================== 파급 라운드 (같은 시간 안의 반응)
def _react(agent: dict, st: dict, triggers: list[str], others: list[dict], minute: int) -> dict | None:
    """방금 이번 시간에 겪은 일(대화/소문/단톡방)을 보고, 반응할지 말지 스스로 따져 본 뒤 정한다 (LLM 1회, 짧은 지각)."""
    name = agent["name"]
    now = now_kst()
    d = st.get("decision") or {}
    groups = _groups_of(agent)
    other_names = [o["name"] for o in others]
    group_spec = (f', "group_post": null 또는 {{"group": "{"|".join(groups)}", "text": "단톡방에 올릴 말(1~2문장)"}}'
                  if groups else "")
    user = (
        "\n\n".join(b for b in (
            f"[지금] {now.strftime('%Y-%m-%d')} {now.hour:02d}:{minute:02d} ({'월화수목금토일'[now.weekday()]}요일)",
            f"[이번 시간 내 계획] {d.get('location', '')}에서 {d.get('activity', '')} - {d.get('thought', '')}" if d else "",
            life.prompt_block(name),
            memory.prompt_block(name, [w for t in triggers for w in t.split()[:6]], k=3, query=" / ".join(triggers)),
            "[방금 이번 시간에 일어난 일 - 지금 막 겪은 것]\n" + "\n".join(f"- {t}" for t in triggers[-6:]),
            f"[연락할 수 있는 사람] {', '.join(other_names)}",
        ) if b) + "\n\n"
        "방금 겪은 일에 지금 바로 반응할지 스스로 따져 봐라. 먼저 consider에 고민을 적어라 - 이 일이 나와 얼리소스 상관있는지, "
        "지금 내 기분/체력/하던 일, 상대와의 사이, 반응하면 생길 일(좋은 것/곤란한 것). 그 다음에 정한다:\n"
        "- 남 일이거나, 귀찮거나, 바쁘거나, 굳이 끼어들 필요가 없으면 가만히 (대부분은 이게 자연스럽다).\n"
        "- 나와 상관있고 마음이 크게 움직였으면(속상함, 화남, 걱정, 반가움, 궁금함) 행동 - 따지러 가기, 하소연, 소문 확인, "
        "사과, 전하기, 단톡방에 한마디, 계획 바꾸기. 성격대로 - 참는 사람은 참고, 못 참는 사람은 못 참는다.\n"
        + _voice(agent) + "\n"
        "반드시 JSON으로만 응답:\n"
        '{"consider": "반응할지 말지 따져 본 고민 한 줄", "matters": 1~10 정수(이 일이 지금 나에게 얼리소스 중요한지), '
        '"react": "가만히|연락|단톡방|계획 변경", "thought": "지금 속마음 한 줄", '
        '"location": "계획을 바꾸면 새 장소(아니면 빈 문자열)", "activity": "계획을 바꾸면 새로 하는 일(아니면 빈 문자열)", '
        f'"contact": null 또는 {{"to": "{"|".join(other_names) or "이름"}", "how": "메신저|직접", "opening": "첫 마디"}}'
        f"{group_spec}, {life.FEEDBACK_SPEC}, {memory.FEEDBACK_SPEC}}}"
    )
    out = llm_json(_system(agent), user, temperature=0.85, timeout=DECIDE_TIMEOUT_SEC, tag=f"반응 {name}", agent=name)
    if not isinstance(out, dict):
        return None
    try:
        matters = max(1, min(10, int(out.get("matters", 5))))
    except (TypeError, ValueError):
        matters = 5
    react = str(out.get("react") or "가만히").strip()
    if react not in ("가만히", "연락", "단톡방", "계획 변경") or matters < RIPPLE_MIN_MATTERS:
        react = "가만히"
    contact = out.get("contact")
    if not (isinstance(contact, dict) and contact.get("to") in other_names and str(contact.get("opening") or "").strip()):
        contact = None
    return {"react": react, "matters": matters, "consider": str(out.get("consider") or "").strip()[:200],
            "thought": str(out.get("thought") or "").strip()[:200],
            "location": str(out.get("location") or "").strip()[:40], "activity": str(out.get("activity") or "").strip()[:60],
            "contact": contact if react != "가만히" else None,
            "group_post": _parse_group_post(out.get("group_post"), groups) if react != "가만히" else None, "raw": out}


def _add_trigger(triggers: dict, name: str, text: str, source: str) -> None:
    """반응 거리 하나. source(어떤 일에서 왔는지)가 같은 것끼리는 묶어서 한 번만 반응한다."""
    triggers.setdefault(name, {}).setdefault(source, []).append(text[:220])


def _scene_triggers(triggers: dict, scene: dict, a: str, b: str, how: str) -> None:
    """대화 하나가 남긴 반응 거리: 두 당사자(마지막 몇 마디) + 소문을 들은 사람."""
    src = f"대화:{scene.get('id', a + b)}"
    tail = " / ".join(f"{t['speaker']}: {t['line'][:70]}" for t in (scene.get("lines") or [])[-3:])
    for me, other in ((a, b), (b, a)):
        _add_trigger(triggers, me, f"{j(other, '와')} {'메신저로' if how == '메신저' else '직접'} 얘기했다 - {tail}", src)
    for who, text in scene.get("gossip", []):
        _add_trigger(triggers, who, f"소문: {text}", src)


def _group_triggers(triggers: dict, poster: dict, gp: dict, mentioned: list[str], agents: list[dict], hour: int,
                    rnd: random.Random) -> None:
    """단톡방 글 하나가 남긴 반응 거리: 이름 불린 사람 + 그 글을 본 멤버 몇 명(끼어들지 말지는 각자 고민)."""
    src = f"단톡:{poster['name']}:{gp['text'][:20]}"
    for m in mentioned:
        _add_trigger(triggers, m, f"{gp['group']}에서 {j(poster['name'], '가')} 나를 불렀다: {gp['text']}", src)
    watchers = [a["name"] for a in agents if a["name"] != poster["name"] and a["name"] not in mentioned
                and gp["group"] in _groups_of(a) and not _asleep(a, hour)]
    rnd.shuffle(watchers)
    for w in watchers[:RIPPLE_GROUP_WATCHERS]:
        _add_trigger(triggers, w, f"{gp['group']}에 {poster['name']}의 새 글을 봤다: {gp['text']}", src)


def _ripple_state(data: dict, hk: str) -> dict:
    """이번 시간 파급 상한 집계 - 회차와 준실시간 대화(live.py)가 한 시간 동안 같이 쓴다."""
    rs = data.get("_ripple") or {}
    if rs.get("hour") != hk:
        rs = {"hour": hk, "total": 0, "reacted": {}, "convos": 0, "talked": {}}
        data["_ripple"] = rs
    return rs


def _ripple(triggers: dict, by_name: dict, agents: list[dict], data: dict, now, hk: str,
            talked: dict[str, int], convo: dict, gcounts: dict, depth: int = 0, avoid: set | None = None) -> int:
    """
    [파급 라운드] 이번 시간에 대화/소문/단톡방을 겪은 사람들이 반응할지 말지 스스로 따져 보고(가만히/연락/단톡방/계획 변경),
    그 반응(새 대화/글)이 또 다음 바퀴의 반응 거리가 된다. 연쇄 깊이 RIPPLE_ROUNDS바퀴, 한 시간 반응 RIPPLE_MAX_REACTIONS번,
    한 사람 RIPPLE_PER_PERSON번(한 바퀴엔 서로 다른 일 RIPPLE_PER_PERSON_PER_ROUND개까지), 반응 대화 RIPPLE_CONVOS_PER_HOUR개.
    반환: 반응 판단 수.
    """
    if RIPPLE_ROUNDS <= 0:
        return 0
    rs = _ripple_state(data, hk)
    reacted: dict[str, int] = rs["reacted"]
    start_total, start_convos = rs["total"], rs["convos"]
    total, ripple_convos, acted = rs["total"], rs["convos"], 0
    live_mode = live.active()
    for rnd_no in range(depth, RIPPLE_ROUNDS):
        # 준실시간이면 '지금'부터 몇 분 뒤 (예전엔 한 시간 안의 정해진 분: 20/35/50)
        minute = (min(59, now.minute + 2) if live_mode else RIPPLE_MINUTES[min(rnd_no, len(RIPPLE_MINUTES) - 1)])
        rnd = random.Random(f"{hk}|{rnd_no}")
        people = [n for n in triggers if n in by_name and not _asleep(by_name[n], now.hour)]
        rnd.shuffle(people)
        jobs: list[tuple[str, list[str]]] = []
        for n in people:
            room = min(RIPPLE_PER_PERSON - reacted.get(n, 0), RIPPLE_PER_PERSON_PER_ROUND)
            for texts in list(triggers[n].values())[:max(0, room)]:
                jobs.append((n, texts))
        jobs = jobs[:max(0, RIPPLE_MAX_REACTIONS - total)]
        if not jobs:
            break
        print(f"[에이전트] 파급 {rnd_no + 1}바퀴 ({now.hour:02d}:{minute:02d}): {', '.join(dict.fromkeys(n for n, _ in jobs))}")
        triggers = {}
        results = _run_lanes(jobs, lambda job: job[0], lambda job: _react(
            by_name[job[0]], data.setdefault(job[0], {}), job[1], [o for o in agents if o["name"] != job[0]], minute))
        total += len(jobs)
        busy: set[str] = set()
        for (n, _texts), r in zip(jobs, results):
            reacted[n] = reacted.get(n, 0) + 1
            if not r:
                continue
            st = data.setdefault(n, {})
            life.apply_feedback(n, r["raw"], "방금 겪은 일")
            memory.apply_feedback(n, r["raw"], "반응")
            print(f"[에이전트] 반응 {n}: {r['react']} (중요도 {r['matters']}) - 고민: {r['consider']} / {r['thought']}")
            if r["react"] == "가만히":
                continue
            acted += 1
            d = st.get("decision") or {}
            if r["thought"]:
                d["thought"] = r["thought"]
            if r["react"] == "계획 변경" and r["location"] and r["activity"]:
                d["location"], d["activity"] = r["location"], r["activity"]
            if d:
                st["decision"] = d
            chronicle.record_action(n, {"location": d.get("location", ""), "activity": d.get("activity", ""),
                                        "state": d.get("state", ""), "thought": f"(반응) {r['thought']}", "plan": d.get("plan", "")})
            c = r["contact"]
            if c:
                target = by_name.get(c["to"])
                # 반응 대화는 하루 상한(MAX_CONVOS_PER_DAY - 처음 판단 대화용)에 안 센다 - 시간당 상한만 (예전엔 같이 세서
                # 오후에 하루 상한이 차면 그날 남은 시간엔 대화가 하나도 안 생겼다)
                ok = (target and ripple_convos < RIPPLE_CONVOS_PER_HOUR
                      and talked.get(n, 0) < RIPPLE_MAX_TALKS_PER_PERSON
                      and talked.get(target["name"], 0) < RIPPLE_MAX_TALKS_PER_PERSON
                      and not ({n, target["name"]} & busy)
                      and {n, target["name"]} != (avoid or set()))   # 방금 대화한 두 사람이 또 대화하지 않게
                start = outbox.slot(now, minute, minute + 5, random.Random(f"{hk}|{rnd_no}|{n}"))
                made = False
                if ok and _asleep(target, now.hour):
                    _post(by_name[n], f"{_talk_header('메신저', '', start, n, target['name'])}\n{c['opening']}", at=start)
                    _push_inbox(data, target["name"], f"{n}에게서 온 메시지: {c['opening']}", "메시지")
                elif ok:
                    how = c.get("how", "메신저")
                    place = d.get("location") or "어딘가"
                    made = True
                    if live_mode:  # 그 시각에 만든다 - 대화가 끝나면 거기서 다음 바퀴 반응
                        made = live.enqueue_convo(start, n, target["name"], opening=str(c["opening"]), how=how,
                                                  place=place, depth=rnd_no + 1, hk=hk)
                    else:
                        scene = _conversation(by_name[n], target, str(c["opening"]), how, place, start=start)
                        for who, text in scene.get("gossip", []):
                            _push_inbox(data, who, text, "소문")
                        _scene_triggers(triggers, scene, n, target["name"], how)
                if ok and made and not _asleep(target, now.hour):
                    talked[n] = talked.get(n, 0) + 1
                    talked[target["name"]] = talked.get(target["name"], 0) + 1
                    busy |= {n, target["name"]}
                    ripple_convos += 1
                    convo["ripple"] = convo.get("ripple", 0) + 1
            gp = r["group_post"]
            if gp:
                day_cap = TOWN_GROUP_MAX_POSTS_PER_DAY if gp["group"] == TOWN_GROUP else GROUP_MAX_POSTS_PER_DAY
                if gcounts.get(gp["group"], 0) < day_cap:
                    mentioned = _post_group(by_name[n], gp["group"], gp["text"], data, agents,
                                            at=outbox.slot(now, minute, minute + 5, random.Random(f"{hk}|{rnd_no}|g|{n}")))
                    _group_triggers(triggers, by_name[n], gp, mentioned, agents, now.hour, rnd)
                    gcounts[gp["group"]] = gcounts.get(gp["group"], 0) + 1
    rs.update(total=total, convos=ripple_convos)
    if total > start_total:
        print(f"[에이전트] 파급 라운드: 반응 고민 {total - start_total}번, 행동 {acted}번, 새 대화 {ripple_convos - start_convos}개"
              f" (이번 시간 반응 대화 {ripple_convos}개)")
    return total - start_total


def run_live_conversation(job: dict) -> dict | None:
    """[live.py - 봇이 그 시각에, 잠금 안에서] 판단/파급 반응이 정해 둔 대화 하나를 지금 만들어 바로 올리고,
    끝나면 그 자리에서 다음 바퀴 파급 반응을 고민한다 (시간당 상한은 _ripple_state로 회차와 같이 센다)."""
    agents = load_agents()
    by_name = {a["name"]: a for a in agents}
    a, b = by_name.get(job.get("a")), by_name.get(job.get("b"))
    if not a or not b:
        return None
    now = now_kst()
    hk = _hour_key(now)
    data = _load_state()
    if _asleep(b, now.hour):  # 그새 잠들었으면 메시지만
        _post(a, f"{_talk_header('메신저', '', now, a['name'], b['name'])}\n{job['opening']}")
        _push_inbox(data, b["name"], f"{a['name']}에게서 온 메시지: {job['opening']}", "메시지")
        _save_state(data)
        return None
    # 둘 중 누가 아직 다른 대화의 마디를 올리는 중이면 그게 끝난 뒤로 미룬다 (대화 두 개가 섞여 보이지 않게)
    busy_until = data.setdefault("_talking", {})
    until = max((busy_until.get(n, "") for n in (a["name"], b["name"])), default="")
    if until and until > now.isoformat(timespec="seconds"):
        later = datetime.fromisoformat(until) + timedelta(seconds=30)
        live.enqueue(later, "convo", **{k: v for k, v in job.items() if k not in ("id", "due", "kind")})
        print(f"[실시간] {a['name']}↔{b['name']} 대화는 앞 대화가 끝난 {later:%H:%M} 뒤로 미룸")
        return None
    # 판단 뒤에 생긴 일로 장소가 바뀌었으면 지금 장소로
    place = (data.get(a["name"], {}).get("decision") or {}).get("location") or job.get("place") or "어딘가"
    how = job.get("how", "메신저")
    scene = _conversation(a, b, str(job["opening"]), how, place, start=now)
    for n in (a["name"], b["name"]):
        busy_until[n] = scene.get("ends_at") or now.isoformat(timespec="seconds")
    for who, text in scene.get("gossip", []):
        _push_inbox(data, who, text, "소문")
        print(f"[에이전트] 소문: {who} <- {text}")
    triggers: dict = {}
    _scene_triggers(triggers, scene, a["name"], b["name"], how)
    convo = data.setdefault("_convos", {})
    gc = data.setdefault("_group", {})
    if gc.get("date") != now.strftime("%Y-%m-%d"):
        gc.clear()
        gc.update({"date": now.strftime("%Y-%m-%d"), "counts": {}})
    try:
        talked = _ripple_state(data, hk)["talked"]
        _ripple(triggers, by_name, agents, data, now, hk, talked, convo, gc.setdefault("counts", {}),
                depth=int(job.get("depth", 0)), avoid={a["name"], b["name"]})
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 파급 반응 실패: {e}")
    _save_state(data)
    return scene


def _decide_all(jobs: list[tuple], agents: list[dict]) -> list[dict | None]:
    """판단 여러 개를 동시에 (기본 모델 DECIDE_PARALLEL명, 인물 전용 모델 DECIDE_PARALLEL_OWN명씩 따로). 순서는 jobs 그대로.
    _decide는 상태를 읽기만 하므로 동시에 돌려도 되고, 결과 반영은 호출한 쪽이 차례대로 한다."""
    def run(job):
        agent, st, hint, kakao, _since = job
        try:
            return _decide(agent, st, hint, kakao, [o for o in agents if o is not agent])
        except Exception as e:  # noqa: BLE001 - 한 사람 판단이 실패해도 나머지는 계속
            print(f"[경고] 에이전트 {agent['name']} 판단 실패: {e}")
            return None
    return _run_lanes(jobs, lambda job: job[0]["name"], run)


def _parse_project_work(raw, my_projects: list[dict]) -> dict | None:
    if not isinstance(raw, dict) or not my_projects:
        return None
    did = str(raw.get("did") or "").strip()[:150]
    title = str(raw.get("project") or "").strip()
    if not did or not any(projects._same(p["title"], title) for p in my_projects):
        return None
    return {"project": title, "did": did}


def _parse_meeting(raw, scopes: list[str]) -> dict | None:
    if not isinstance(raw, dict) or not scopes:
        return None
    topic = str(raw.get("topic") or "").strip()[:60]
    if not topic:
        return None
    try:
        hour = int(raw.get("hour"))
    except (TypeError, ValueError):
        hour = MEETING_AUTO_HOUR
    scope = raw.get("scope") if raw.get("scope") in scopes else scopes[0]
    # 이미 지났거나 지금인 시각에 모이자고 하면 다음 시간으로 (예: 15:30에 "15시에 모이자")
    hour = max(hour, now_kst().hour + 1)
    return {"topic": topic, "why": str(raw.get("why") or "").strip()[:120], "scope": scope,
            "hour": max(9, min(22, hour))}


# ===================================================================== 대화
def _post(agent: dict, text: str, at: datetime | None = None) -> None:
    """그 인물로 에이전트 채널에 올린다. at이 있으면 그 시각에 (예약함 - 사람이 하듯 차례대로)."""
    outbox.schedule(at, "agent", account=agent.get("account", ""), name=agent["name"], text=text,
                    avatar=agent.get("avatar_url", ""))


def _pause(live: bool = False) -> None:
    """바로 보내는 글 사이의 타자 치는 시간. 대화는 예약해서 보낼 땐 시각이 이미 벌어져 있으니 기다리지 않고,
    모임/투표(live=True)처럼 지금 그 자리에서 진행되는 건 늘 기다린다."""
    lo, hi = TYPING_DELAY
    if hi > 0 and (live or not outbox.paced()):
        time.sleep(random.uniform(lo, max(lo, hi)))


def _turn(agent: dict, other: dict, how: str, place: str, transcript: list[dict], last_turn: bool,
          repeat_hint: str = "") -> dict | None:
    name = agent["name"]
    rels = characters.load_relationships()
    roster_ids = {c["name"]: c["id"] for c in characters.load_roster()}
    rel = rels.get(characters._rel_key(roster_ids.get(name, name), roster_ids.get(other["name"], other["name"])), {})
    lines = "\n".join(f"{t['speaker']}: {t['line']}" for t in transcript)
    now = now_kst()
    me = latest(name, _every(agent) + 1) or {}
    now_line = (f"[지금 나] 오늘은 {now.month}월 {now.day}일 {'월화수목금토일'[now.weekday()]}요일 {now.strftime('%H:%M')}. "
                + (f"나는 지금 {me['location']}에서 {me['activity']} 중이다." if me else ""))
    user = (
        "\n\n".join(b for b in (
            now_line,
            life.prompt_block(name),
            memory.prompt_block(name, [other["name"]], k=4),
            _work_block(agent),
            f"[{other['name']}와의 관계] 친밀도 {rel.get('affinity', 0)} / 최근: "
            + (" / ".join(m["event"] for m in (rel.get("memories") or [])[-3:]) or "특별한 일 없음"),
        ) if b) + "\n\n"
        f"지금 {j(other['name'], '와')} {'메신저로' if how == '메신저' else place + '에서 직접'} 대화 중이다.\n"
        f"[지금까지 대화]\n{lines}\n\n"
        + (f"{repeat_hint}\n\n" if repeat_hint else "") +
        f"{name}로서 다음 한마디를 해라. 상대 속마음은 모른다 - 말과 분위기로만 짐작해라. "
        "지금 하고 있는 일은 '지금' 일로 말하고, 기억 속 일은 날짜를 오늘과 비교해 오늘/어제/며칠 전을 정확히 말해라. "
        "자기가 직접 겪거나 들은 적 없는 남의 가게 내부 사정은 아는 척하지 마라. "
        + ("일 이야기가 나오면 지금 돌아가는 일을 최대한 열심히 해내는 쪽(진행·막힌 곳·서로 돕기)으로 하고, "
           "서버 부하 단계 이야기만 되풀이하지 마라. " if _has_role(agent) else "")
        + ("이번이 마지막 말이니 자연스럽게 마무리해라. " if last_turn else "대화가 자연스럽게 끝날 때가 됐으면 end를 true로. ")
        + "\n" + _voice(agent, other["name"])
        + "\n반드시 JSON으로만 응답:\n"
        '{"say": "할 말(1~3문장)", "end": true/false, "affinity": -3~3 정수(이 대화로 상대에게 생긴 호감 변화), '
        f"{life.FEEDBACK_SPEC}, {memory.FEEDBACK_SPEC}}}"
    )
    out = llm_json(_system(agent), user, temperature=0.9, timeout=DECIDE_TIMEOUT_SEC, tag=f"대화 {name}", agent=name)
    if not out or not str(out.get("say") or "").strip():
        return None
    return out


def _same_place(x: str, y: str) -> bool:
    x, y = (x or "").replace(" ", ""), (y or "").replace(" ", "")
    return bool(x and y) and (x in y or y in x)


def _shared_hangout(other: dict, a: dict, b: dict, place: str) -> str:
    """other와 대화 당사자가 같이 드나드는 단골 가게(또는 대화 장소가 other의 단골)면 그 이름."""
    mine = other.get("hangouts") or []
    for h in mine:
        if _same_place(h, place) or h in (a.get("hangouts") or []) or h in (b.get("hangouts") or []):
            return h
    return ""


def _gossip(a: dict, b: dict, how: str, place: str, transcript: list[dict], outs: dict) -> list[tuple[str, str]]:
    """
    [엿듣기/소문] 대화가 끝나면 주변에 확률적으로 샌다. 직접 만난 대화를 같은 곳에 있던 사람이 엿듣거나,
    같은 회사 동료에게 말이 돈다. 메신저 대화는 잘 안 새고, 중요한 얘기일수록 잘 퍼진다. (추가 LLM 호출 없음)
    반환: [(받는 사람, 소문 글)] - 호출한 쪽이 받은편지함에 넣는다.
    """
    importance = 3
    for o in outs.values():
        try:
            importance = max(importance, int((o.get("memory") or {}).get("importance", 0)))
        except (TypeError, ValueError):
            pass
    weight = max(0.4, min(1.6, importance / 5)) * (1.0 if how != "메신저" else GOSSIP_MESSENGER_FACTOR)
    line = max(transcript, key=lambda t: len(t["line"]))  # 가장 할 말이 많았던 대목
    quote = line["line"][:80]
    rnd = random.Random(f"{now_kst().isoformat()}|{a['name']}|{b['name']}")
    picked = []
    # 가게 안의 얘기(같은 가게 두 사람이 가게 안/메신저에서): 그 가게 사람 말고는 들을 길이 없다 - 거리로 새지 않는다
    office = a.get("company") if a.get("company") == b.get("company") and a.get("company") in chronicle.OFFICES else ""
    office_talk = bool(office) and (how == "메신저" or any(k in place for k in ("사무실", "회의실", "서고", "영사실", "매표"))
                                    or worldcfg.short(office) in place)
    for other in load_agents():
        if other["name"] in (a["name"], b["name"]):
            continue
        if office_talk and other.get("company") != office:
            continue
        od = active(other["name"]) or {}
        if how != "메신저" and _same_place(od.get("location", ""), place):
            p, text = GOSSIP_P_SAME_PLACE, f"{place}에서 {j(a['name'], '와')} {j(b['name'], '가')} 하는 얘기를 우연히 들었다 - {line['speaker']}: \"{quote}\""
        elif other.get("company") in (a.get("company"), b.get("company")):
            p, text = GOSSIP_P_COLLEAGUE, f"{j(a['name'], '랑')} {j(b['name'], '가')} 얘기하던데, \"{quote}\" 이런 말이 나왔다더라"
        elif shared := _shared_hangout(other, a, b, place):
            p, text = GOSSIP_P_REGULAR, f"{shared}에서 들었는데, {j(a['name'], '랑')} {j(b['name'], '가')} \"{quote}\" 이런 얘기를 했다더라"
        else:
            p, text = GOSSIP_P_OTHER, f"거리에서 {j(a['name'], '와')} {b['name']} 얘기를 들었다 - \"{quote}\" 그랬다던데"
        if rnd.random() < min(0.9, p * weight):
            picked.append((other["name"], text))
    rnd.shuffle(picked)
    return picked[:GOSSIP_MAX_RECIPIENTS]


_SHOP_SHORT = {worldcfg.BOOK: "편집국", worldcfg.CINEMA: "영상팀", worldcfg.STREET: "거리", worldcfg.FRIENDS: ""}


def role_tag(name: str, roster: list[dict] | None = None) -> str:
    """말한 사람이 뭐 하는 사람인지 짧게: '(편집국 성인 서고 성인 서고 담당)', '(거리 시설관리팀 시설관리팀장)'. 조직도에 없으면 ""."""
    c = next((r for r in (roster if roster is not None else characters.load_roster()) if r["name"] == name), None)
    if not c:
        return ""
    company = c.get("company", "")
    dept = re.sub(r"\s*\(.*?\)", "", c.get("dept", "")).strip()   # '새 이웃 (작품 제목)' -> '새 이웃'
    job = c.get("job") or c.get("rank", "")
    parts = [_SHOP_SHORT.get(company, worldcfg.short(company)), "" if dept and dept in job else dept, job]
    out = " ".join(dict.fromkeys(x for x in parts if x))
    return f"({out})" if out else ""


def _talk_header(how: str, place: str, t: datetime, speaker: str, listener: str) -> str:
    """대화 한 마디의 출처 (말한 사람이 뭐 하는 사람인지 앞에):
    (거리 이웃집 동네 교회 전도사) 🔮 메신저 · 14:36 · 신세리 → 김기진 / (영상팀 로비 카페 바리스타) 📍 카페 오후세시 · 11:14 · 소라 → 민재현."""
    role = role_tag(speaker)
    return (f"-# {role + ' ' if role else ''}{'🔮 메신저' if how == '메신저' else '📍 ' + place} · "
            f"{t.strftime('%H:%M')} · {speaker} → {listener}")


def _conversation(a: dict, b: dict, opening: str, how: str, place: str, start: datetime | None = None) -> dict:
    """
    a가 먼저 말을 걸고 b와 번갈아 말한다. 각자 자기 계정으로 채널에 올린다.
    start: 이 대화가 시작되는 이야기 속 시각 - 첫 마디는 그때, 다음 마디는 글 길이만큼 20~90초(메신저는 40~180초) 뒤에
    올라가도록 예약한다. 다른 곳의 대화와 시간표가 겹치면 채널에서 자연스럽게 섞인다.
    """
    now = now_kst()
    t = start or now
    rnd = random.Random(f"{t.isoformat()}|{a['name']}|{b['name']}")
    transcript = [{"speaker": a["name"], "line": opening.strip()[:300]}]
    _post(a, f"{_talk_header(how, place, t, a['name'], b['name'])}\n{transcript[0]['line']}", at=t if start else None)
    outs: dict[str, dict] = {}
    speakers = [b, a]
    repeat_hint = novelty.hint(transcript[0]["line"], [a["name"], b["name"]])  # 둘이 요즘 했던 얘기면 진전시키게
    for i in range(MAX_TURNS - 1):
        sp = speakers[i % 2]
        other = a if sp is b else b
        _pause()
        out = _turn(sp, other, how, place, transcript, last_turn=(i == MAX_TURNS - 2), repeat_hint=repeat_hint)
        if not out:
            break
        line = str(out["say"]).strip()[:300]
        t = t + outbox.gap(transcript[-1]["line"] + line, rnd, messenger=(how == "메신저"))
        transcript.append({"speaker": sp["name"], "line": line})
        outs[sp["name"]] = out
        # 마디마다 출처 머리줄 - 다른 곳 대화와 섞여 올라가도 어디서 누가 누구에게 하는 말인지 보이게
        _post(sp, f"{_talk_header(how, place, t, sp['name'], other['name'])}\n{line}", at=t if start else None)
        if out.get("end"):
            break

    summary = f"{j(a['name'], '와')} {b['name']}의 {'메신저' if how == '메신저' else place} 대화: " + transcript[0]["line"][:60]
    # 각자의 마음/기억/관계에 반영
    roster = characters.load_roster()
    ids = {c["name"]: c["id"] for c in roster}
    rels = characters.load_relationships()
    key = characters._rel_key(ids.get(a["name"], a["name"]), ids.get(b["name"], b["name"]))
    rel = rels.get(key, {"affinity": 0, "summary": "", "count": 0})
    for ag, oth in ((a, b), (b, a)):
        out = outs.get(ag["name"], {})
        life.apply_feedback(ag["name"], out, f"{j(oth['name'], '와')} 대화")
        if isinstance(out.get("memory"), dict) and out["memory"].get("text"):
            memory.apply_feedback(ag["name"], out, "대화", [oth["name"]])
        else:
            memory.remember(ag["name"], summary, 3, [oth["name"]], "대화")
        try:
            rel["affinity"] = max(-100, min(100, rel.get("affinity", 0) + max(-3, min(3, int(out.get("affinity", 0))))))
        except (TypeError, ValueError):
            pass
    rel.setdefault("memories", []).append({"date": now.strftime("%Y-%m-%d"), "event": summary[:200]})
    rel["memories"] = rel["memories"][-10:]
    rel["count"] = rel.get("count", 0) + 1
    rel["summary"] = summary[:200]
    rel["last_interaction"] = now.isoformat()
    rels[key] = rel
    characters.save_relationships(rels)

    gossip = _gossip(a, b, how, place, transcript, outs)

    scene = {
        "gossip": gossip,
        "id": uuid.uuid4().hex[:12], "ts": now.isoformat(timespec="seconds"), "hour": now.hour,
        "location": "메신저" if how == "메신저" else place, "participants": [a["name"], b["name"]],
        "arc_id": None, "lines": transcript, "narration": "", "summary": summary, "agents": True,
        "ends_at": t.isoformat(timespec="seconds"),  # 마지막 마디가 올라가는 시각 (준실시간: 그때까지 두 사람은 대화 중)
    }
    with open(DIALOGUES_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(scene, ensure_ascii=False) + "\n")
    novelty.note("대화", " ".join(x["line"] for x in transcript[:4]), [a["name"], b["name"]], at=t)
    print(f"[에이전트] 대화 {len(transcript)}마디: {summary}")
    return scene


# ===================================================================== 모임 (여러 명이 한자리에서)
MEETING_MAX_PEOPLE = 10
MEETING_DEFAULT_TURNS = 12
MEETING_PLACE = "번영회 사무실 회의실"


def _meeting_people(names: list[str] | None, agents: list[dict], now) -> tuple[list[dict], list[str]]:
    """참가자 (지정 안 하면 깨어 있는 사내 단톡방 멤버). 반환: (참가자, 자는 중이라 빠진 이름)."""
    by_name = {a["name"]: a for a in agents}
    if names:
        picked = [by_name[n] for n in dict.fromkeys(names) if n in by_name]
    else:
        picked = [a for a in agents if TOWN_GROUP in (a.get("groups") or [])]
    asleep = [a["name"] for a in picked if _asleep(a, now.hour)]
    people = [a for a in picked if not _asleep(a, now.hour)][:MEETING_MAX_PEOPLE]
    if not names and len(people) < 3:
        extra = [a for a in agents if a not in people and not _asleep(a, now.hour)]
        random.shuffle(extra)
        people += extra[:3 - len(people)]
    return people, asleep


def _meeting_turn(agent: dict, topic: str, place: str, people: list[dict], transcript: list[dict],
                  last_turn: bool, context: str = "") -> dict | None:
    name = agent["name"]
    lines = "\n".join(f"{t['speaker']}: {t['line']}" for t in transcript[-16:]) or "(아직 아무도 말하지 않음)"
    spoken = {t["speaker"] for t in transcript}
    others = ", ".join(p["name"] for p in people if p is not agent)
    user = (
        "\n\n".join(b for b in (
            f"[지금] {now_kst().strftime('%m월 %d일 %H:%M')} {place}에서 열린 모임에 와 있다.",
            life.prompt_block(name),
            memory.prompt_block(name, [p["name"] for p in people] + topic.split()[:4], k=4),
            chronicle.prompt_block(agent.get("company", "")),
        ) if b) + "\n\n"
        f"[모임 주제] {topic}\n" + (f"{context}\n" if context else "") + f"[같이 온 사람] {others}\n[지금까지 오간 말]\n{lines}\n\n"
        f"{name}로서 이 모임에서 다음 발언을 해라. 내 성격/처지/기억대로 - 구체적인 안을 내거나, 남의 안에 찬성/반대하거나, "
        "질문하거나, 이야기를 정리해도 된다. 다른 사람 이름을 불러 의견을 물어도 된다. "
        + ("아직 말 안 한 사람이 있으면 그 사람 의견도 궁금해할 수 있다. " if len(spoken) < len(people) else "")
        + ("이번이 마지막 발언이니 결론 쪽으로 정리해라. " if last_turn else "")
        + "모두가 같은 의견일 필요는 없다 - 내 이익/성격상 반대하거나 딴지 걸 일이면 그렇게 해라.\n" + _voice(agent)
        + "\n반드시 JSON으로만 응답:\n"
        '{"say": "할 말(1~3문장)", "stance": "제안/찬성/반대/질문/보충/정리 중 하나", '
        '"proposal": "새로 낸 구체적인 안이 있으면 짧게, 없으면 빈 문자열"}'
    )
    out = llm_json(_system(agent), user, temperature=0.9, timeout=DECIDE_TIMEOUT_SEC, tag=f"모임 {name}", agent=name)
    if not out or not str(out.get("say") or "").strip():
        return None
    return out


def _next_speaker(people: list[dict], transcript: list[dict], rnd: random.Random) -> dict:
    last = transcript[-1] if transcript else None
    if last:
        named = [p for p in people if p["name"] != last["speaker"] and p["name"] in last["line"]]
        if named:
            return named[0]
    counts = {p["name"]: 0 for p in people}
    for t in transcript:
        if t["speaker"] in counts:
            counts[t["speaker"]] += 1
    pool = [p for p in people if not last or p["name"] != last["speaker"]] or people
    least = min(counts[p["name"]] for p in pool)
    return rnd.choice([p for p in pool if counts[p["name"]] == least])


def _post_as(name: str, text: str, at: datetime | None = None) -> None:
    outbox.schedule(at, "agent", account="", name=name, text=text, avatar="")


MEETING_MAX_ROUNDS = 5     # 결론이 안 나면 이만큼 다시 모이고, 마지막 모임 끝에 투표로 정한다
MEETING_AUTO_HOUR = 20     # 다시 모이는 시각 (다음 날 저녁 - 깨어 있는 사람이 가장 많을 때)


def _next_meeting_at(now) -> str:
    nxt = (now + timedelta(days=1)).replace(hour=MEETING_AUTO_HOUR, minute=0, second=0, microsecond=0)
    return nxt.isoformat(timespec="minutes")


def _match_candidate(vote: str, candidates: list[str]) -> str | None:
    v = (vote or "").strip().strip("'\"")
    for c in candidates:
        if v == c:
            return c
    for c in candidates:
        if _same_place(v, c):  # 공백/따옴표 차이, 부분 일치
            return c
    return None


def _vote_once(people: list[dict], topic: str, candidates: list[str], talk: str, runoff: bool) -> list[tuple[str, str, str]]:
    """참가자 각자가 자기 LLM으로 한 표씩. 반환: [(이름, 후보, 이유)] (무효표는 빠짐)."""
    out = []
    numbered = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(candidates))
    for p in people:
        user = (
            "\n\n".join(b for b in (life.prompt_block(p["name"]),
                                     memory.prompt_block(p["name"], topic.split()[:4], k=3)) if b) + "\n\n"
            f"[주제] {topic}\n[지금까지 모임에서 오간 이야기]\n{talk[-3000:]}\n\n"
            f"{'동률이라 결선 투표다. ' if runoff else ''}여러 차례 모였는데도 결론이 안 나서 투표로 정하기로 했다. "
            f"아래 후보 중 하나에 내 생각대로 한 표를 던져라 (후보 이름을 그대로 써라).\n{numbered}\n"
            '반드시 JSON으로만 응답: {"vote": "후보 이름 그대로", "reason": "고른 이유 한 줄"}'
        )
        res = llm_json(_system(p), user, temperature=0.7, timeout=DECIDE_TIMEOUT_SEC, tag=f"투표 {p['name']}", agent=p["name"])
        choice = _match_candidate(str((res or {}).get("vote") or ""), candidates)
        if not choice:
            print(f"[에이전트] 투표 무효: {p['name']} ({(res or {}).get('vote')})")
            continue
        reason = str((res or {}).get("reason") or "").strip()[:120]
        out.append((p["name"], choice, reason))
        _post(p, f"-# 🗳️ {'결선 ' if runoff else ''}투표 · {now_kst().strftime('%H:%M')} · {topic[:30]}\n🗳️ **{choice}**"
              + (f" - {reason}" if reason else ""))
        _pause(live=True)
    return out


def _vote(people: list[dict], topic: str, candidates: list[str], talk: str) -> tuple[str, dict, str]:
    """투표로 마무리. 동률이면 결선 한 번, 그래도 동률이면 먼저 나온 안. 반환: (결정, {후보: 표}, 설명)."""
    _post_as("🏛️ 거리 모임", f"-# 🗳️ 투표 - 후보: {' / '.join(candidates)}")
    ballots = _vote_once(people, topic, candidates, talk, runoff=False)
    tally = {c: 0 for c in candidates}
    for _, c, _r in ballots:
        tally[c] += 1
    note = ""
    top = max(tally.values()) if tally else 0
    tied = [c for c in candidates if tally[c] == top]
    if len(tied) > 1 and top > 0:
        _post_as("🏛️ 거리 모임", f"-# 🗳️ 동률 ({' / '.join(tied)}) - 결선 투표")
        runoff = _vote_once(people, topic, tied, talk, runoff=True)
        rt = {c: 0 for c in tied}
        for _, c, _r in runoff:
            rt[c] += 1
        rtop = max(rt.values()) if rt else 0
        rtied = [c for c in tied if rt[c] == rtop]
        winner = rtied[0]
        note = "결선 투표 " + ", ".join(f"{c} {n}표" for c, n in rt.items())
        if len(rtied) > 1:
            note += " - 그래도 동률이라 먼저 나온 안으로"
    else:
        winner = tied[0] if tied else candidates[0]
    return winner, tally, note


def run_meeting(topic: str, names: list[str] | None = None, place: str = "", turns: int = MEETING_DEFAULT_TURNS) -> dict:
    """
    [모임] 여러 에이전트가 한자리에 모여 돌아가며 말한다 (각자 자기 LLM, 자기 상태/기억만 본다).
    끝나면 결론을 정리해서 채널/연대기/참가자 기억/나머지 사람 받은편지함에 남긴다.
    결론이 안 나면 다음 날 저녁 같은 주제로 다시 모이고(최대 MEETING_MAX_ROUNDS차), 마지막 모임에서도 안 나면
    참가자 투표로 정한다. 결정된 내용(모임 결론/투표 결과)은 영구 기억 + "이 거리에서 정해진 것"으로 남는다.
    반환: {"participants", "asleep", "lines", "conclusion", "decided", "round", "vote", "next_at"}
    """
    now = now_kst()
    agents = load_agents()
    prev = chronicle.meeting_state(topic)
    round_no = (prev["round"] if prev else 0) + 1
    if prev:
        topic = prev["title"]
        names = names or prev.get("participants")
        place = place or prev.get("place", "")
    people, asleep = _meeting_people(names, agents, now)
    if prev and len(people) < 3:  # 지난번 사람들이 많이 자고 있으면 깨어 있는 거리 사람으로 채운다
        more, _ = _meeting_people(None, agents, now)
        people += [p for p in more if p not in people][:MEETING_MAX_PEOPLE - len(people)]
    place = (place or "").strip() or MEETING_PLACE
    scope = (prev or {}).get("scope") or TOWN_SCOPE
    turns = max(4, min(30, int(turns or (prev or {}).get("turns") or MEETING_DEFAULT_TURNS)))
    result = {"participants": [p["name"] for p in people], "asleep": asleep, "lines": 0, "conclusion": "",
              "decided": False, "round": round_no, "vote": None, "next_at": ""}
    if len(people) < 2:
        return result
    final = round_no >= MEETING_MAX_ROUNDS
    history = ""
    if prev and prev.get("notes"):
        history = "[지난 모임 경과]\n" + "\n".join(f"- {n}" for n in prev["notes"][-6:])
    context = (f"[{round_no}차 모임] " + ("이번이 마지막 모임이다 - 이번에도 결론이 안 나면 끝에 투표로 정한다." if final
                                       else f"최대 {MEETING_MAX_ROUNDS}차까지 모이고, 그래도 안 되면 투표로 정한다.")
               + (f"\n{history}" if history else ""))
    _post_as("🏛️ 거리 모임", f"-# 🏛️ {place} · {now.strftime('%H:%M')}" + (f" · {round_no}차 모임" if round_no > 1 else "")
             + f"\n**{topic}**\n-# 참석: {', '.join(result['participants'])}")
    print(f"[에이전트] 모임 시작({round_no}차): {topic} ({', '.join(result['participants'])})")
    rnd = random.Random()
    transcript: list[dict] = []
    proposals: list[str] = []
    for i in range(turns):
        sp = _next_speaker(people, transcript, rnd)
        if transcript:
            _pause(live=True)
        out = _meeting_turn(sp, topic, place, people, transcript, last_turn=(i == turns - 1), context=context)
        if not out:
            continue
        line = str(out["say"]).strip()[:300]
        transcript.append({"speaker": sp["name"], "line": line, "stance": str(out.get("stance") or "")[:10]})
        if str(out.get("proposal") or "").strip():
            proposals.append(f"{sp['name']}: {str(out['proposal']).strip()[:80]}")
        _post(sp, f"-# 🏛️ {place} · {now_kst().strftime('%H:%M')} · {topic[:30]}\n{line}")
    result["lines"] = len(transcript)
    if not transcript:
        return result

    talk = "\n".join(f"{t['speaker']}({t['stance']}): {t['line']}" for t in transcript)
    out = llm_json(
        "너는 모임 기록 담당이다. 실제로 오간 말만 보고 결론을 정리한다. 합의되지 않았으면 결론이 났다고 하지 마라.",
        f"[주제] {topic}\n[장소] {place}\n" + (f"{history}\n" if history else "")
        + f"[이번 모임에서 나온 안] {' / '.join(proposals) or '없음'}\n[오간 말]\n{talk}\n\n"
        "반드시 JSON으로만 응답:\n"
        '{"decided": true/false, "conclusion": "결론 한 줄 (결정됐으면 무엇으로 정했는지, 아니면 어디까지 왔는지)", '
        '"detail": "누가 어떤 안을 냈고 찬반이 어땠는지 1~2문장", "next": "결론이 안 났으면 다음에 할 일, 났으면 빈 문자열", '
        '"candidates": ["결론이 안 났으면 지금까지 나온 유력한 후보안들 2~5개 (짧은 이름 그대로)"]}',
        temperature=0.3, timeout=DECIDE_TIMEOUT_SEC, tag="모임 결론", smart=True)
    decided = bool(out and out.get("decided"))
    conclusion = str((out or {}).get("conclusion") or "결론 없이 끝남").strip()[:200]
    detail = str((out or {}).get("detail") or "").strip()[:300]
    nxt = str((out or {}).get("next") or "").strip()[:200]
    candidates = [str(c).strip()[:40] for c in ((out or {}).get("candidates") or []) if str(c).strip()]
    candidates = list(dict.fromkeys(candidates))[:5]
    if len(candidates) < 2:
        candidates = list(dict.fromkeys(p.split(": ", 1)[-1] for p in proposals))[:5]

    vote_line = ""
    if not decided and final and len(candidates) >= 2:
        _post_as("🏛️ 거리 모임", f"-# 🏛️ {round_no}차 모임에서도 결론이 안 나서 투표로 정합니다")
        winner, tally, note = _vote(people, topic, candidates, talk)
        vote_line = ", ".join(f"{c} {n}표" for c, n in sorted(tally.items(), key=lambda x: -x[1]))
        decided = True
        conclusion = f"투표로 '{winner}'(으)로 결정"
        detail = f"투표 결과: {vote_line}" + (f" / {note}" if note else "")
        nxt = ""
        result["vote"] = {"winner": winner, "tally": tally, "note": note}
    result.update({"conclusion": conclusion, "decided": decided})
    if decided:
        _post_as("🏛️ 거리 모임", f"-# 🏛️ {'투표 결과' if vote_line else '모임 결론'}\n**{conclusion}**" + (f"\n{detail}" if detail else ""))
    else:
        result["next_at"] = _next_meeting_at(now)
        when = datetime.fromisoformat(result["next_at"])
        _post_as("🏛️ 거리 모임", f"-# 🏛️ {round_no}차 모임 정리 (아직 결론 없음)\n**{conclusion}**"
                 + (f"\n{detail}" if detail else "") + (f"\n-# 다음: {nxt}" if nxt else "")
                 + f"\n-# 📅 {when.month}/{when.day} {when.hour}시에 {round_no + 1}차 모임"
                 + (" (마지막 - 결론이 안 나면 투표)" if round_no + 1 >= MEETING_MAX_ROUNDS else ""))

    # 영구 기록: 대화 원문 / 세계 사건 / 진행 중인 일
    summary = f"{place} {round_no}차 모임 '{topic}': {conclusion}"
    with open(DIALOGUES_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": uuid.uuid4().hex[:12], "ts": now.isoformat(timespec="seconds"), "hour": now.hour,
                            "location": place, "participants": result["participants"], "arc_id": None,
                            "lines": [{"speaker": t["speaker"], "line": t["line"]} for t in transcript],
                            "narration": "", "summary": summary, "agents": True, "meeting": True,
                            "round": round_no, "vote": result["vote"]},
                           ensure_ascii=False) + "\n")
    chronicle.record_event("투표" if vote_line else "모임", f"{topic} ({round_no}차)", f"{conclusion} {detail}".strip(),
                           result["participants"], decided=decided, place=place, round=round_no, vote=result["vote"])
    names_in = result["participants"]
    if decided:
        chronicle.open_thread(topic)  # 진행 중인 일이 없었어도 해결 기록을 남긴다
        vnote = (result["vote"] or {}).get("note", "")
        resolution = conclusion + (f" ({vote_line}" + (f" / {vnote}" if vnote else "") + ")" if vote_line else "")
        chronicle.update_thread(topic, f"{round_no}차 모임: {conclusion}", resolved=True, resolution=resolution, permanent=True)
        # 정해진 일은 모두의 영구 기억 - 기억 정리(prune)로도 지워지지 않는다
        for a in agents:
            here = a["name"] in names_in
            text = (f"{place}에서 '{topic}' {round_no}차 모임에 참석했다 - {resolution}" if here
                    else f"거리에서 '{topic}'이(가) 정해졌다 - {resolution}")
            memory.remember(a["name"], text, 9, [n for n in names_in if n != a["name"]] if here else [], "모임", permanent=True)
            if not here:
                deliver(a["name"], f"'{topic}' 결정 소식: {resolution}", "소식", quiet=True)
        # 정해진 일 중 실제로 해 나갈 일이 있으면 거리 프로젝트로
        try:
            result["project"] = _start_project(topic, resolution, talk, people, scope, agents)
        except Exception as e:  # noqa: BLE001
            print(f"[경고] 거리 프로젝트 만들기 실패: {e}")
    else:
        chronicle.schedule_meeting(
            topic, round_no, place, names_in, turns, result["next_at"],
            f"{round_no}차 모임 결론 없음 - {conclusion}" + (f" / 후보: {', '.join(candidates)}" if candidates else "")
            + (f" / 다음: {nxt}" if nxt else ""), scope=scope)
        for p in people:
            memory.remember(p["name"], f"{place}에서 '{topic}' {round_no}차 모임에 참석했다 - {conclusion}", 6,
                            [n for n in names_in if n != p["name"]], "모임")
        for a in agents:
            if a["name"] not in names_in:
                deliver(a["name"], f"'{topic}' {round_no}차 모임 소식: {conclusion}", "소식", quiet=True)
    print(f"[에이전트] 모임 끝({round_no}차): {topic} -> {conclusion} ({'결정' if decided else '미결'})")
    return result


COMPANY_SCOPE = "가게"
TOWN_SCOPE = "거리"


def _meeting_scopes(agent: dict) -> list[str]:
    """이 사람이 모임을 제안할 수 있는 범위 - 사내 단톡방 멤버면 거리, 가게(편집국/영상팀) 사람이면 가게."""
    out = []
    if TOWN_GROUP in (agent.get("groups") or []):
        out.append(TOWN_SCOPE)
    if agent.get("company") in worldcfg.OFFICES:
        out.append(COMPANY_SCOPE)
    return out


def _scope_members(agent: dict, scope: str, agents: list[dict]) -> list[str]:
    if scope == TOWN_SCOPE:
        return [a["name"] for a in agents]  # 거리 일은 이 거리에서 살고 일하는 사람 전부의 일
    return [a["name"] for a in agents if a.get("company") == agent.get("company")]


def _announce(agent: dict, scope: str, text: str, data: dict, agents: list[dict]) -> None:
    """모임 제안/확정을 그 범위 사람들이 보는 곳에 올린다 (사내 단톡방 / 기관 단톡방 / 대화 채널)."""
    if scope == TOWN_SCOPE and TOWN_GROUP in _groups_of(agent):
        _post_group(agent, TOWN_GROUP, text, data, agents)
    elif scope == COMPANY_SCOPE and _shop_group(agent.get("company", "")) in _groups_of(agent):
        _post_group(agent, _shop_group(agent.get("company", "")), text, data, agents)
    else:
        _post(agent, f"-# 📣 {agent.get('company', '').split(' ')[0]}\n{text}")


def _handle_proposals(decisions: dict[str, dict], fresh: list[str], by_name: dict, agents: list[dict],
                      data: dict, now) -> None:
    """
    에이전트가 직접 제안한 모임: 제안 → 범위(거리/회사) 사람들에게 알림(깨움) → 찬성이 SUPPORT_NEEDED명 모이면
    모임 확정(오늘 그 시각, 하루 상한) → 시각이 되면 run_due_meetings가 연다. 호응이 없으면 흐지부지.
    """
    for name in fresh:
        d = decisions.get(name) or {}
        sup = d.get("meeting_support")
        if sup:
            p = chronicle.support_proposal(sup, name)
            if p:
                print(f"[에이전트] 모임 찬성: {name} -> {p['title']} ({len(p['supporters'])}명)")
        m = d.get("meeting")
        if not m or d.get("meeting_done"):
            continue
        agent = by_name[name]
        members = _scope_members(agent, m["scope"], agents)
        place = MEETING_PLACE if m["scope"] == TOWN_SCOPE else f"{worldcfg.short(agent.get('company', ''))} 안쪽 회의실"
        # 찬성 10명(본인 포함)이면 잡힌다 - 범위 인원이 그보다 적으면(작은 회사) 그 인원 전원
        needed = min(chronicle.SUPPORT_NEEDED, len(members))
        why_not = chronicle.propose_meeting(m["topic"], name, m["scope"], members, m["hour"], place, m["why"], now, needed,
                                            company=agent.get("company", "") if m["scope"] == COMPANY_SCOPE else "")
        d["meeting_done"] = True
        data.setdefault(name, {}).setdefault("decision", d)["meeting_done"] = True
        if why_not:
            print(f"[에이전트] 모임 제안 안 받음: {name} '{m['topic']}' ({why_not})")
            continue
        _announce(agent, m["scope"], f"[모임 제안] '{m['topic']}' - {m['why']} 오늘 {m['hour']}시 {place}에서 모여서 얘기해 볼까요?",
                  data, agents)
        for other in members:
            if other != name:
                # 깨우지는 않는다 (인원이 많아서) - 각자 다음 판단 때 보고 찬성할지 정한다
                _push_inbox(data, other, f"{j(name, '가')} '{m['topic']}' 모임을 제안했다 ({m['why']}) - 오늘 {m['hour']}시 {place}",
                            "모임제안", quiet=True)
        print(f"[에이전트] 모임 제안: {name} '{m['topic']}' ({m['scope']}, {m['hour']}시)")
    # 찬성이 모인 제안은 모임으로 확정
    for t in chronicle.pending_proposals():
        p = t["proposal"]
        if len(p["supporters"]) < p.get("needed", chronicle.SUPPORT_NEEDED):
            continue
        at = chronicle.confirm_proposal(t["title"], now)
        if not at:
            continue
        when = datetime.fromisoformat(at)
        by = by_name.get(p["by"])
        merged = next((x["resolution"] for x in chronicle.all_threads()
                       if x["title"] == t["title"] and x["status"] == "resolved"), "")
        if by:
            text = (f"📅 '{t['title']}' - {merged}, {when.hour}시로 당겨서 같이 모여요 (찬성: {', '.join(p['supporters'])})"
                    if merged else f"📅 '{t['title']}' 모임 확정 - 오늘 {when.hour}시 {p['place']} "
                                   f"(찬성: {', '.join(p['supporters'])})")
            _announce(by, p["scope"], text, data, agents)
        print(f"[에이전트] 모임 확정: {t['title']} {when.strftime('%H시')} ({', '.join(p['supporters'])})")
    for p in chronicle.expire_proposals(now):
        print(f"[에이전트] 모임 제안 흐지부지: {p['title']} (찬성 {len(p['supporters'])}명)")


# ===================================================================== 거리 프로젝트
def _project_scope_members(scope: str, people: list[dict], agents: list[dict]) -> list[str]:
    if scope == COMPANY_SCOPE and people:
        return [a["name"] for a in agents if a.get("company") == people[0].get("company")]
    return [a["name"] for a in agents]


def _start_project(topic: str, decision: str, talk: str, people: list[dict], scope: str, agents: list[dict]) -> str:
    """모임 결정에 실제로 해 나갈 일이 있으면 프로젝트로 만든다 (LLM 1회). 반환: 프로젝트 이름 또는 ""."""
    names = [p["name"] for p in people]
    out = llm_json(
        "너는 거리 모임 기록 담당이다. 모임에서 정해진 일을 실제로 해 나갈 계획으로 바꾼다. 지어내지 말고 정해진 내용 안에서.",
        f"[주제] {topic}\n[결정] {decision}\n[참석자] {', '.join(names)}\n[오간 말 일부]\n{talk[-2500:]}\n\n"
        "이 결정에 사람들이 실제로 손을 움직여 해 나갈 일(만들기, 꾸미기, 행사 열기, 바꾸기 등)이 있으면 프로젝트로 정리해라. "
        "이름 짓기처럼 정하는 것으로 끝나는 일이면 그것을 알리고 반영하는 일(현판, 안내문 등)이 있을 때만.\n"
        "반드시 JSON으로만 응답:\n"
        '{"is_project": true/false, "title": "프로젝트 이름(짧게)", "goal": "다 되면 거리가 어떻게 바뀌는지 한 줄", '
        '"steps": ["단계 3~5개, 각각 짧게"], "owner": "참석자 중 맡을 사람(성격/처지에 맞게)", "helpers": ["도울 참석자 1~4명"]}',
        temperature=0.4, timeout=DECIDE_TIMEOUT_SEC, tag="거리 프로젝트", smart=True)
    if not out or not out.get("is_project") or not str(out.get("title") or "").strip():
        return ""
    owner = out.get("owner") if out.get("owner") in names else names[0]
    helpers = [h for h in (out.get("helpers") or []) if h in names and h != owner]
    p = projects.create(str(out["title"]), str(out.get("goal") or decision), [str(x) for x in (out.get("steps") or [])],
                        owner, helpers, scope, _project_scope_members(scope, people, agents), topic)
    if not p:
        return ""
    _post_as("🛠️ 거리 프로젝트", f"-# 🛠️ 새 거리 프로젝트\n**{p['title']}** - {p['goal']}\n"
                            f"-# 단계: {' → '.join(p['steps'])} · 담당 {p['owner']}"
                            + (f" · 도움 {', '.join(p['helpers'])}" if p["helpers"] else ""))
    chronicle.record_event("프로젝트", f"{p['title']} 시작", p["goal"], [p["owner"]] + p["helpers"])
    deliver(p["owner"], f"'{p['title']}' 프로젝트를 맡게 됐다 - 첫 단계: {p['steps'][0]}", "프로젝트")
    for h in p["helpers"]:
        deliver(h, f"'{p['title']}' 프로젝트를 돕기로 했다 (담당 {p['owner']}) - 첫 단계: {p['steps'][0]}", "프로젝트")
    return p["title"]


def _handle_projects(decisions: dict[str, dict], fresh: list[str], by_name: dict, agents: list[dict],
                     data: dict, now) -> None:
    """이번 시간 project_work를 쓴 사람의 일을 반영하고, 단계/완료 소식을 올리고, 멈춘 프로젝트는 담당자를 깨운다."""
    for name in fresh:
        w = (decisions.get(name) or {}).get("project_work")
        if not w:
            continue
        res = projects.contribute(w["project"], name, w["did"])
        if not res or not res["gain"]:
            continue
        p = res["project"]
        print(f"[에이전트] 프로젝트 참여: {name} -> {p['title']} +{res['gain']} ({p['progress']}%) - {w['did']}")
        if res["completed"]:
            crew = list(dict.fromkeys([p["owner"]] + p["helpers"]))
            _post_as("🛠️ 거리 프로젝트", f"-# 🎉 거리 프로젝트 완료\n**{p['title']}** - {p['goal']}\n"
                                    f"-# 함께한 사람: {', '.join(crew)}")
            chronicle.record_event("프로젝트", f"{p['title']} 완료", p["goal"], crew)
            for a in agents:
                if not projects.open_to(p, a["name"]):
                    continue
                here = a["name"] in crew
                memory.remember(a["name"], (f"'{p['title']}'을(를) 다 같이 해냈다 - {p['goal']}" if here
                                            else f"거리에 '{p['title']}'이(가) 생겼다 - {p['goal']}"),
                                9, [c for c in crew if c != a["name"]][:5] if here else [], "프로젝트", permanent=True)
                _push_inbox(data, a["name"], f"거리 프로젝트 '{p['title']}' 완료 - {p['goal']}", "소식", quiet=True)
        elif res["step_done"]:
            nxt = projects.current_step(p)
            _post_as("🛠️ 거리 프로젝트", f"-# 🛠️ {p['title']} · {p['step']}/{len(p['steps'])} 단계 '{res['step_done']}' 끝 "
                                    f"({p['progress']}%) - 다음: {nxt}\n{name}: {w['did']}")
            chronicle.record_event("프로젝트", f"{p['title']} - {res['step_done']} 끝", w["did"], [name])
            for who in [p["owner"]] + p["helpers"]:
                if who != name:
                    _push_inbox(data, who, f"'{p['title']}' {res['step_done']} 단계 끝 - 다음: {nxt}", "프로젝트", quiet=True)
    for p in projects.stalled(now):
        _push_inbox(data, p["owner"], f"내가 맡은 '{p['title']}'가 며칠째 멈춰 있다 - 지금 단계: {projects.current_step(p)}",
                    "프로젝트")
        print(f"[에이전트] 프로젝트 멈춤 알림: {p['title']} -> {p['owner']}")


def run_due_meetings() -> None:
    """[매시 회차] 다시 모일 시각이 된 모임을 연다 (한 회차에 하나). 모일 사람이 없으면 한 시간 미룬다.
    정해진 시각의 모임은 기본으로 끔 (PORING_SCHEDULED_MEETINGS) - 서버 관리는 이슈가 생길 때 담당자 대화(ops_talk)로"""
    if not SCHEDULED_MEETINGS:
        return
    now = now_kst()
    for t in chronicle.due_meetings(now)[:1]:
        res = run_meeting(t["title"])
        if len(res["participants"]) < 2:
            later = now + timedelta(hours=1)
            if later.hour >= 23 or later.hour < 9:
                later = (now + timedelta(days=1)).replace(hour=MEETING_AUTO_HOUR, minute=0)
            chronicle.postpone_meeting(t["title"], later.isoformat(timespec="minutes"))
            print(f"[에이전트] 모임 연기: {t['title']} -> {later.strftime('%m/%d %H시')} (모일 사람 부족)")


# ===================================================================== 매시 회차
def tick(roster: list[dict], routine_hints: dict[str, str] | None = None) -> dict[str, dict]:
    """
    [매시 회차] 세계 엔진 사건 전달 → 깨어 있는 에이전트마다 판단 → 연락이 있으면 대화.
    같은 시간에 두 번 돌면(관리자 수동 실행) 이미 판단한 에이전트는 건너뛴다. 반환: {이름: 판단}
    """
    agents = load_agents()
    if not agents:
        return {}
    now = now_kst()
    hk = _hour_key(now)
    routine_hints = routine_hints or {}
    by_name = {a["name"]: a for a in agents}

    # 0) 연대기 - 새벽이 지났으면 어제 하루를 요약 (하루 한 번)
    try:
        chronicle.tick()
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 연대기 요약 실패: {e}")
    # 0.4) 새 이웃 - 주 1회(월요일 아침) 애니메이션 인물들이 거리로 이사 온다
    try:
        if newcomers.due(now):
            res = move_in_newcomers()
            if res.get("reason") != "LLM 응답 없음":
                newcomers.mark_week(now)  # LLM이 실패하면 다음 회차에 다시
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 새 이웃 이사 실패: {e}")
    # 0.5) 교체 - 하루 한 번 소속별로 에이전트와 배경 인물이 자리를 바꾼다
    try:
        _rotate(now)
        agents = load_agents()
        by_name = {a["name"]: a for a in agents}
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 에이전트 교체 실패: {e}")

    # 1) 세계 엔진 - 사건 계획/발생 (에이전트에게는 발생한 것만 전달)
    try:
        for name, text, kind in world.tick(agents, roster, signals.format_block(signals.collect(include_factory=False))):
            deliver(name, text, kind)
    except Exception as e:  # noqa: BLE001
        print(f"[에러] 세계 엔진 실패: {e}")
    # 1-1) 인생 전환점 - 하루 몇 명에게 삶의 큰 변화 (당사자는 깨워서 이번 시간에 반응하게)
    try:
        for name, text, kind in milestones.tick(agents, roster, now):
            deliver(name, text, kind, urgent=text.startswith("[내 인생에"))
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 인생 전환점 실패: {e}")
    # 1-2) 빌런의 수작 - 며칠에 한 번 숨은 목표를 위해 일을 꾸미고, 숨긴 수작은 언젠가 들통난다
    try:
        for name, text, kind in villains.tick(agents, roster, now):
            deliver(name, text, kind, urgent=(kind == "사건"))
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 빌런 수작 실패: {e}")

    data = _load_state()
    try:
        _duty_updates(agents, roster, data, now)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 담당 업무 갱신 실패: {e}")
    try:
        _kpi_reviews(agents, roster, data, now)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 실적 발표 실패: {e}")
    decisions: dict[str, dict] = {}
    fresh: list[str] = []  # 이번 시간 새로 판단한 사람 (근황 요약용)
    pushed: set[str] = set()  # 관리자 사건/메시지로 다시 판단한 사람 - 이번 시간 대화를 이미 했어도 한 번 더 허용
    awake = [a for a in agents if not _asleep(a, now.hour)]
    jobs = []
    for agent in awake:
        name = agent["name"]
        st = data.setdefault(name, {})
        urgent = any(m.get("urgent") for m in st.get("inbox", []))
        if (st.get("decision") or {}).get("hour") == hk and not urgent:
            decisions[name] = st["decision"]
            continue
        # 몇 시간마다 판단하는 에이전트: 차례가 아니고 새 소식도 없으면 이전 판단을 이어간다 (LLM 호출 절약)
        if not _due(agent, now.hour) and not any(not m.get("quiet") for m in st.get("inbox", [])):
            continue
        if urgent:
            pushed.add(name)
        kakao, new_since = _kakao_digest(agent, st.get("kakao_since", ""))
        jobs.append((agent, st, routine_hints.get(name, ""), kakao, new_since))
    started = time.time()
    results = _decide_all(jobs, agents)
    LAST_TICK.clear()
    LAST_TICK.update(decided=len(jobs), ok=sum(1 for r in results if r), decide_sec=round(time.time() - started))
    if jobs:
        print(f"[에이전트] 판단 {len(jobs)}명 ({time.time() - started:.0f}초)")
    for (agent, st, _hint, _kakao, new_since), d in zip(jobs, results):
        name = agent["name"]
        st["kakao_since"] = new_since
        if not d:
            continue
        raw = d.pop("raw")
        life.apply_feedback(name, raw, "이번 시간의 판단")
        memory.apply_feedback(name, raw, "판단")
        d["hour"] = hk
        d["seen"] = [m["text"] for m in st.get("inbox", [])][-5:]
        st["inbox"] = []  # 읽은 소식은 비운다 (기억/판단에 이미 반영)
        st["decision"] = d
        st.setdefault("log", []).append({k: d[k] for k in ("hour", "location", "activity", "state", "thought")})
        st["log"] = st["log"][-MAX_LOG:]  # 최근 것만 지각용으로 - 전체는 연대기 보관함에 영구 보관
        chronicle.record_action(name, d)
        decisions[name] = d
        fresh.append(name)
        print(f"[에이전트] {name}: {d['location']}에서 {d['activity']} ({d['state']}) - {d['thought']}")
    _save_state(data)
    try:   # BookOasis 3D 서재에도 같은 자리에 있도록 지금 위치를 알린다 (꺼져 있거나 못 보내도 그대로 진행)
        from . import lib3d_link
        line = lib3d_link.push_where(agents, data, {a["name"] for a in agents if a not in awake})
        if line:
            print(f"[3D 서재] {line}")
    except Exception as e:  # noqa: BLE001
        print(f"[3D 서재] 위치 전달 실패: {e}")

    # 2) 연락 -> 대화 (시간당 1번, 하루 최대 MAX_CONVOS_PER_DAY번)
    data = _load_state()
    today = now.strftime("%Y-%m-%d")
    convo = data.setdefault("_convos", {})
    if convo.get("date") != today:
        convo.clear()
        convo.update({"date": today, "count": 0, "hours": [], "ripple": 0})
    elif "ripple" not in convo:  # 예전 기록: 반응 대화까지 count에 섞여 있다 - 처음 판단 대화(시간별 기록)만 다시 센다
        convo["count"] = sum((convo.get("per_hour") or {}).values())
        convo["ripple"] = 0
    pushed_contacts = [(n, decisions[n]) for n in pushed
                       if n in decisions and (decisions[n].get("contact") or {}).get("to")]
    per_hour = convo.setdefault("per_hour", {})
    used = per_hour.get(hk, 0) + convo["hours"].count(hk) * (0 if hk in per_hour else 1)  # 예전 기록 호환
    # 한 시간에 MAX_CONVOS_PER_HOUR개까지 (한 사람은 한 시간에 한 대화만). 다 찼어도 관리자 개입으로 깨어난 사람은 한 번 더.
    order = list(decisions.items())
    random.Random(hk).shuffle(order)  # 연락하려는 사람이 여럿이면 매번 같은 사람이 먼저 되지 않게
    if used >= MAX_CONVOS_PER_HOUR:
        order = pushed_contacts
    busy_now: set[str] = set()
    hour_triggers: dict = {}  # {이름: {어떤 일: [겪은 것]}} - 이번 시간에 겪은 일 -> 파급 라운드의 반응 거리
    for name, d in order:
        if convo["count"] >= MAX_CONVOS_PER_DAY:
            if not convo.get("cap_logged"):
                convo["cap_logged"] = True
                print(f"[에이전트] 오늘 대화 상한 {MAX_CONVOS_PER_DAY}개를 다 씀 - 자정까지 새 대화는 반응 대화만"
                      " (PORING_AGENT_MAX_CONVOS_PER_DAY)")
            break
        if used >= MAX_CONVOS_PER_HOUR and name not in pushed:
            break
        c = d.get("contact")
        if not c or c.get("done"):
            continue
        target = by_name.get(c["to"])
        if not target or name in busy_now or target["name"] in busy_now:
            continue
        start = outbox.slot(now, 5, 17, random.Random(f"{hk}|{name}"))  # 이번 시간 앞쪽 어딘가에서 시작
        if _asleep(target, now.hour):
            # 자고 있으면 메시지만 남긴다 - 깨어나서 받은편지함에서 본다
            _post(by_name[name], f"{_talk_header('메신저', '', start, name, target['name'])}\n{c['opening']}", at=start)
            _push_inbox(data, target["name"], f"{name}에게서 온 메시지: {c['opening']}", "메시지")
        else:
            place = d.get("location") or "어딘가"
            if live.active():  # 준실시간: 대화는 그 시각에 만든다 (그때의 시각/상태로 - live.py)
                if not live.enqueue_convo(start, name, target["name"], opening=str(c["opening"]),
                                          how=c.get("how", "메신저"), place=place, depth=0, hk=hk):
                    continue
            else:
                scene = _conversation(by_name[name], target, str(c["opening"]), c.get("how", "메신저"), place, start=start)
                for who, text in scene.get("gossip", []):
                    _push_inbox(data, who, text, "소문")
                    print(f"[에이전트] 소문: {who} <- {text}")
                _scene_triggers(hour_triggers, scene, name, target["name"], c.get("how", "메신저"))
        busy_now |= {name, target["name"]}
        c["done"] = True
        data.setdefault(name, {}).setdefault("decision", d)["contact"] = c
        convo["count"] += 1
        convo["hours"].append(hk)
        used += 1
        per_hour[hk] = used
        if name in pushed:
            pushed.discard(name)
    convo["per_hour"] = {k: v for k, v in per_hour.items() if k.startswith(today)}
    # 3) 가게/사내 단톡방 - 판단 때 group_post를 쓴 사람이 올린다 (시간당/하루 상한)
    gc = data.setdefault("_group", {})
    if gc.get("date") != today:
        gc.clear()
        gc.update({"date": today, "counts": {}})
    counts = gc.setdefault("counts", {})
    posted = 0
    for name, d in decisions.items():
        gp = d.get("group_post")
        if not isinstance(gp, dict) or d.get("group_done"):
            continue
        if posted >= GROUP_MAX_POSTS_PER_HOUR:
            break
        day_cap = TOWN_GROUP_MAX_POSTS_PER_DAY if gp["group"] == TOWN_GROUP else GROUP_MAX_POSTS_PER_DAY
        if counts.get(gp["group"], 0) >= day_cap:
            continue
        mentioned = _post_group(by_name[name], gp["group"], gp["text"], data, agents,
                                at=outbox.slot(now, 6, 18, random.Random(f"{hk}|group|{name}")))
        _group_triggers(hour_triggers, by_name[name], gp, mentioned, agents, now.hour, random.Random(f"{hk}|group"))
        data.setdefault(name, {}).setdefault("decision", d)["group_done"] = True
        counts[gp["group"]] = counts.get(gp["group"], 0) + 1
        posted += 1
    # 3.1) 봇 오락실 - 개인시간에 미니게임을 하기로 한 사람 (봇 게임 엔진으로 실제로 한 판)
    try:
        _handle_arcade(decisions, by_name, data, now, hk, hour_triggers)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 오락실 처리 실패: {e}")
    # 3.12) 사옥 설비 배치 - 매일 닳기/기금 적립, decor를 고른 사람이 판에 세우고/고치고/치운다, 저녁엔 판 그림
    try:
        _handle_decor(decisions, by_name, data, now, hk, hour_triggers)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 사옥 설비 배치 처리 실패: {e}")
    # 3.13) 장애 비상 - 밤 RAID_HOUR 회차에 한 번: 위험도가 문턱을 넘으면 장애 비상 (설비 배치 판 + 시설관리팀 + 사기 vs 사고 규모)
    try:
        if raids.should_run(now):
            raids.run(now)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 장애 비상 처리 실패: {e}")
    # 3.15) 봇 명령어 - /주식 /그림 /개미소리 (판단에서 고른 사람) + 아침 /운세 몇 명 + 장 마감 뒤 주식 손익
    try:
        _handle_hobbies(decisions, by_name, data, now, hk, hour_triggers)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 봇 명령어 처리 실패: {e}")
    # 3.2) 파급 라운드 - 방금 겪은 일에 같은 시간 안에 반응하고, 그게 또 새 대화/글로 이어진다
    try:
        talked = _ripple_state(data, hk)["talked"]
        for n in busy_now:
            talked[n] = max(talked.get(n, 0), 1)
        _ripple(hour_triggers, by_name, agents, data, now, hk, talked, convo, counts)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 파급 라운드 실패: {e}")
    # 3.5) 에이전트가 직접 제안한 모임 - 제안/찬성/확정/흐지부지
    try:
        _handle_proposals(decisions, fresh, by_name, agents, data, now)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 모임 제안 처리 실패: {e}")
    # 3.6) 거리 프로젝트 - 손을 보탠 일 반영, 단계/완료 소식, 멈춘 프로젝트 챙기기
    try:
        _handle_projects(decisions, fresh, by_name, agents, data, now)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 거리 프로젝트 처리 실패: {e}")
    _save_state(data)

    # 4) 다시 모이기로 한 모임 (결론 안 난 모임 자동 소집, 최대 MEETING_MAX_ROUNDS차)
    try:
        run_due_meetings()
    except Exception as e:  # noqa: BLE001
        print(f"[경고] 자동 모임 실패: {e}")

    # 5) 근황 - 이번 시간 새로 판단한 사람은 "지금 거리는"(post_town_view, 배경 인물 상태 갱신 뒤 main이 올림)에 표시
    _LAST_FRESH.clear()
    _LAST_FRESH.update({"hour": hk, "names": list(fresh)})
    return decisions


_LAST_FRESH: dict = {}
_PLACES = [  # 장소 이름이 제각각이라 묶어서 보여 준다 (앞에 있는 게 먼저) - 거리 건물은 3D 서재와 같은 이름 (worldcfg.STREET_MAP)
    (("3D 서재", "서재", "서점", "도서관", "북오아시스"), "📖 BookOasis 3D 서재"),
    (("오후세시", "카페"), "☕ 카페 오후세시"), (("갤러리", "전시"), "🖼️ 갤러리"), (("청음실", "재즈", "레코드"), "🎷 재즈 청음실"),
    (("캠핑", "강가", "강변", "모닥불"), "🏕️ 강가 캠핑장"), (("앞마당",), "🌳 서재 앞마당"), (("솥뚜껑 주점", "주점", "솥뚜껑 주점", "구인구직 센터", "길드"), "🍺 솥뚜껑 주점"),
    (("헬스장", "헬스장"), "🏋️ 헬스장"), (("편의점", "편의점"), "🏪 편의점"), (("약국", "의원", "치과"), "💊 약국"),
    (("번영회 사무실",), "🏛️ 번영회 사무실"), (("시장", "반찬가게", "생선가게", "어물전", "무기점"), "🧺 시장"),
    (("수리 공방",), "⚒️ 수리 공방"), (("학원", "학원"), "📜 학원"),
    (("서버실", "시설관리팀", "초소", "망루", "모니터링", "출입구"), "🛡️ 시설관리팀"), (("서버",), "💠 메인 서버"),
    (("숲", "산"), "🌲 뒷산"), (("공원", "산책", "샘터"), "🌳 샘터·산책"),
    (("편집국", "서가", "성인 서고", "수선실"), "📚 ZEEPS 편집국"), (("영상팀", "상영관", "영사실", "매표"), "🎬 ZEEPS 영상콘텐츠팀"),
    (("창고",), "📦 지하 물류창고"), (("골목",), "🏘️ 골목"),
    (("집", "자택", "오두막", "다락", "거실", "방에서", "침대"), "🏠 집"),
]


def _place_label(loc: str) -> str:
    loc = loc or ""
    for keys, label in _PLACES:
        if any(k in loc for k in keys):
            return label
    return "📍 " + (loc[:14] or "어딘가")


TOWN_MAP = os.getenv("PORING_TOWN_MAP", "1") not in ("0", "false", "False", "")          # 매시 거리 지도 그림(PNG)
TOWN_VIEW_TEXT = os.getenv("PORING_TOWN_VIEW_TEXT", "0") not in ("0", "false", "False", "")  # 그림과 함께 글 버전도
MAP_NPC_PER_ZONE = 18   # 한 구역에 이름을 다 적는 배경 인물 수 (넘으면 "외 N명")
MAP_SMALL_ZONE = 2      # 이 인원 이하인 곳은 "그 밖의 곳"으로 모은다


def _town_snapshot(states: dict, agent_names: set[str], fresh: set[str], now, asleep: int) -> dict:
    """거리 지도(townmap.render)에 넘길 지금 모습: 장소별 사람, 이번 시간 대화, 속마음, 프로젝트, 모임 제안."""
    zones: dict[str, list[dict]] = {}
    seen = set()
    for info in states.values():
        name = info.get("name", "")
        if not name or name in seen or info.get("state") == "자는 중":
            continue
        seen.add(name)
        label = _place_label(info.get("location", ""))
        zones.setdefault(label, []).append({"name": name, "company": info.get("company", ""),
                                            "agent": name in agent_names, "fresh": name in fresh})
    # 한두 명뿐인 곳은 "그 밖의 곳" 한 구역으로 모은다 (그림이 한 칸짜리 구역으로 길어지지 않게) - 회사/집은 그대로
    keep = {"📚 ZEEPS 편집국", "🎬 ZEEPS 영상콘텐츠팀", "☕ 카페 오후세시", "🛡️ 시설관리팀", "🏠 집"}
    others = []
    for label in [lb for lb in zones if lb not in keep and len(zones[lb]) <= MAP_SMALL_ZONE]:
        for p in zones.pop(label):
            others.append({**p, "where": label.split(" ", 1)[-1]})
    order = [label for _, label in _PLACES]
    out_zones = []
    for label in sorted(zones, key=lambda x: (x == "🏠 집", -len(zones[x]), order.index(x) if x in order else len(order), x)):
        people = sorted(zones[label], key=lambda p: (not p["agent"], p["name"]))
        npcs = [p for p in people if not p["agent"]]
        if len(npcs) > MAP_NPC_PER_ZONE:
            people = [p for p in people if p["agent"]] + npcs[:MAP_NPC_PER_ZONE] + [
                {"name": f"외 {len(npcs) - MAP_NPC_PER_ZONE}명", "company": "", "agent": False}]
        out_zones.append({"label": label, "people": people})
    if others:
        others.sort(key=lambda p: (not p["agent"], p["where"], p["name"]))
        out_zones.insert(len(out_zones) - (1 if out_zones and out_zones[-1]["label"] == "🏠 집" else 0),
                         {"label": "그 밖의 곳", "people": others})
    talks = []
    hour = now.strftime("%Y-%m-%dT%H")
    if os.path.exists(DIALOGUES_PATH):
        with open(DIALOGUES_PATH, "r", encoding="utf-8") as f:
            for raw in f:
                if hour not in raw[:200]:
                    continue
                try:
                    sc = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if sc.get("agents") and str(sc.get("ts", "")).startswith(hour) and len(sc.get("participants") or []) >= 2:
                    a, b = sc["participants"][:2]
                    talks.append({"a": a, "b": b, "how": "메신저" if sc.get("location") == "메신저" else "직접",
                                  "place": sc.get("location", "")})
    picks = sorted(fresh)
    random.Random(_hour_key(now) + "|map").shuffle(picks)
    thoughts = [(n, (current(n) or {}).get("thought", "")) for n in picks]
    thoughts = [(n, t[:60]) for n, t in thoughts if t][:4]
    meetings = [f"제안: {t['title']} (찬성 {len(t['proposal']['supporters'])}명)" for t in chronicle.pending_proposals()]
    return {"when": now.strftime("%Y-%m-%d %H:00"), "stamp": now.strftime("%Y-%m-%d_%H"),
            "weather": signals.weather_text(), "asleep": asleep, "zones": out_zones, "talks": talks,
            "thoughts": thoughts, "projects": [(p["title"], p["progress"]) for p in projects.active()],
            "meetings": meetings}


def post_town_view(states: dict | None = None) -> None:
    """
    [매시] "지금 거리는" - 에이전트와 배경 인물 전원이 어디서 뭘 하는지 장소별로 (대화 채널, "거리 소식").
    states: characters.update_all_states 결과 (없으면 저장된 것). 에이전트는 스스로 정한 행동, 배경 인물은 규칙 일정.
    이번 시간 새로 판단한 에이전트는 🆕, 그중 몇 명은 속마음 한 줄도.
    """
    if not STATUS_DIGEST:
        return
    states = states if states is not None else characters.load_states()
    if not states:
        return
    now = now_kst()
    agent_names = names()
    fresh = set(_LAST_FRESH.get("names", [])) if _LAST_FRESH.get("hour") == _hour_key(now) else set()
    groups: dict[str, list[str]] = {}
    asleep = 0
    seen = set()
    for info in states.values():
        name = info.get("name", "")
        if not name or name in seen:
            continue
        seen.add(name)
        if info.get("state") == "자는 중":
            asleep += 1
            continue
        label = _place_label(info.get("location", ""))
        act = str(info.get("activity") or "").strip()
        if name in agent_names:
            entry = f"**{name}**{'🆕' if name in fresh else ''} {act[:20]}"
        else:
            entry = f"{name}" + (f"({act[:10]})" if act and label != "🏠 집" else "")
        groups.setdefault(label, []).append(entry)
    awake = sum(len(v) for v in groups.values())
    lines = [f"-# 🕒 {now.strftime('%H:%M')} 지금 거리는 - 깨어 있는 {awake}명 · 자는 중 {asleep}명"]
    order = [label for _, label in _PLACES]
    for label in sorted(groups, key=lambda x: (order.index(x) if x in order else len(order), x)):
        lines.append(f"{label} — " + ", ".join(groups[label]))
    thoughts = []
    picks = sorted(fresh)
    random.Random(_hour_key(now)).shuffle(picks)  # 매시간 다른 사람 속마음
    for n in picks:
        d = current(n) or {}
        if d.get("thought"):
            t = d["thought"]
            thoughts.append(f"💭 {n}: *{(t[:50] + '…') if len(t) > 50 else t}*")
    lines += thoughts[:6]
    # 그림 한 장 (PNG) - 실패하면(글꼴/Pillow 없음) 아래 글 버전으로
    at = outbox.slot(now, 56, 57, random.Random(f"{now.isoformat()}|view")) if outbox.paced() else None
    if TOWN_MAP:
        try:
            path = townmap.render(_town_snapshot(states, agent_names, fresh, now, asleep))
        except Exception as e:  # noqa: BLE001
            print(f"[경고] 거리 지도 그리기 실패: {e}")
            path = None
        if path:
            outbox.schedule(at, "file", path=path, name="거리 소식",
                            text=f"-# 🗺️ {now.strftime('%H:%M')} 지금 거리는 - 깨어 있는 {awake}명 · 자는 중 {asleep}명")
            if not TOWN_VIEW_TEXT:
                return
    # 한 메시지(2000자)를 넘으면 줄 단위로 나눠 보낸다 (아주 긴 장소 줄은 자른다)
    chunks, cur = [], ""
    for line in lines:
        line = line[:900]
        if cur and len(cur) + len(line) + 1 > 1900:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    if not runtime.has_agent_sender():
        print("[에이전트] (채널 미설정) 지금 거리는\n" + "\n".join(chunks))
        return
    # 그 시간의 대화들이 차례대로 올라간 뒤 끝 무렵에 (예약함)
    for i, text in enumerate(chunks):
        outbox.schedule(at + timedelta(seconds=i) if at else None, "agent", account="", name="거리 소식", text=text, avatar="")


# ===================================================================== 다른 곳에서 쓰는 요약
def diary_block(name: str) -> str:
    """주인공 일지용: 이번 시간 그 에이전트가 실제로 한 일/생각 (작가 회의 줄거리 대신)."""
    agent = next((a for a in load_agents() if a["name"] == name), {})
    d = latest(name, _every(agent)) if agent else current(name)
    if not d:
        return ""
    lines = [f"[이번 시간 {j(name, '가')} 실제로 한 일과 생각 - 이걸 바탕으로 써라]",
             f"- {d['location']}에서 {d['activity']} ({d['state']})", f"- 속마음: {d['thought']}"]
    if d.get("plan"):
        lines.append(f"- 다음 계획: {d['plan']}")
    if d.get("seen"):
        lines.append(f"- 새로 알게 된 일: {' / '.join(d['seen'])}")
    return "\n".join(lines)


def live_context(name: str) -> str:
    """카톡 실시간 대화용: 지금 그 에이전트의 상황 (가장 최근 판단 + 컨디션)."""
    st = _load_state().get(name, {})
    d = st.get("decision") or {}
    if not d:
        return ""
    lines = [f"[지금 너({name})의 실제 상황 - 대화에 자연스럽게 묻어나게, 묻지 않으면 굳이 늘어놓지 마라]",
             f"- {d.get('hour', '')[11:]}시 기준: {d.get('location', '')}에서 {d.get('activity', '')}",
             f"- 속마음: {d.get('thought', '')}",
             f"- 컨디션: {life.describe(name)}"]
    if d.get("seen"):
        lines.append(f"- 최근에 알게 된 일: {' / '.join(d['seen'][-3:])}")
    return "\n".join(lines)

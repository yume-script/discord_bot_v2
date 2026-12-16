"""
모든 설정값의 단일 진입점.
다른 모듈은 os.environ을 직접 읽지 말고 여기서 import해서 쓴다.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
# 포링 이야기 변수는 따로 (scripts/split_env.py로 나눔) - .env 다음에 읽어서 같은 변수가 둘 다 있으면 .env 값
load_dotenv(BASE_DIR / "poring.env")

# [수정] .env에서 `KEY=   # 설명`처럼 빈 값 뒤에 주석을 붙이면 python-dotenv가 주석을 값으로 읽는다
# (그래서 int()에서 봇이 죽고 재시작을 반복했다). "#"로 시작하는 값은 빈 값으로 본다.
for _k, _v in list(os.environ.items()):
    if _v.strip().startswith("#"):
        os.environ[_k] = ""


def _int(name: str, default: int | str = 0) -> int:
    """정수 설정. 비었거나 숫자가 아니면(오타 등) 봇을 죽이지 않고 기본값을 쓴다."""
    raw = os.environ.get(name, str(default)).strip()
    try:
        return int(raw or default or 0)
    except ValueError:
        print(f"[settings] {name}={raw!r} 는 숫자가 아니라서 기본값 {default}을 씀 (.env 확인)")
        return int(default or 0)


def _csv_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


# --- Discord ---
DISCORD_BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
# [신규] 애순이 디스코드 계정(말하기 전용, core/side_accounts.py). 비우면 애순이 답장도 아메하나 계정으로.
AESUN_BOT_TOKEN = os.environ.get("AESUN_BOT_TOKEN", "")
# [신규] 소라 디스코드 계정 - 맡은 일 없이 로그인만 해 둔다 (core/side_accounts.py). 상태 메시지는 선택.
SORA_BOT_TOKEN = os.environ.get("SORA_BOT_TOKEN", "")
SORA_BOT_ACTIVITY = os.environ.get("SORA_BOT_ACTIVITY", "")
# 보조 계정 키 목록 - 키마다 {KEY}_BOT_TOKEN / {KEY}_BOT_ACTIVITY 를 읽는다 (애순이/소라는 항상 포함).
# 포링푸드 에이전트를 늘릴 때 여기에 키를 더하고 poring_food/data/agents.json에 인물을 추가한다.
SIDE_BOT_KEYS = os.environ.get("SIDE_BOT_KEYS", "aesun,sora,kaje")
DISCORD_GUILD_ID = _int("DISCORD_GUILD_ID", 0)
DISCORD_LOG_CHANNEL_IDS = _csv_ids(os.environ.get("DISCORD_LOG_CHANNEL_IDS"))

# 머니 시스템을 마음대로 조정할 수 있는 디스코드 유저ID 목록 (comma-separated).
# 카톡 릴레이 메시지는 브릿지 계정이 author라서 진짜 관리자인지 판별 불가 - 관리자 명령은
# 디스코드에서 직접 실행할 때만 허용된다.
ADMIN_DISCORD_IDS = _csv_ids(os.environ.get("ADMIN_DISCORD_IDS"))

# --- Kakao (디스코드 채널 릴레이 방식 - 원본 봇과 동일, 실제 브릿지 코드로 형식 확인함) ---
# 브릿지가 카톡 메시지를 "{발신자명}//{방ID}//{유저ID}" 닉네임으로 인코딩해서 아래 채널들에
# 일반 디스코드 메시지로 올려준다. 이 봇은 별도 수신 서버 없이 on_message에서 파싱만 한다.
# [신규] 카톡 애순이 말투 전용 - 이 사람들에겐 해요체(친한 동료), 나머지는 합쇼체(직장인 응대).
# 권한과는 무관하다(카톡은 여전히 관리자 판별 불가 - 도구 권한은 항상 비관리자). 카톡 유저ID(member_no)나
# 카톡 이름으로 지정한다. 이름은 바꿀 수 있으니 유저ID를 권장.
KAKAO_FAMILIAR_USER_IDS = {x.strip() for x in os.environ.get("KAKAO_FAMILIAR_USER_IDS", "").split(",") if x.strip()}
KAKAO_FAMILIAR_NAMES = {x.strip() for x in os.environ.get("KAKAO_FAMILIAR_NAMES", "유메미루").split(",") if x.strip()}
KATALK_BRIDGE_URL = os.environ.get("KATALK_BRIDGE_URL", "")  # 답장을 내보낼 때만 사용
KATALK_LINKED_CHANNEL_IDS = _csv_ids(os.environ.get("KATALK_LINKED_CHANNEL_IDS"))  # 기존 TARGET_THREAD_IDS
NICKNAME_DELIMITER = os.environ.get("NICKNAME_DELIMITER", "//")

# --- 자율 응답(호출어 없이 확률적으로 참견) 설정 - core/autonomous_reply.py ---
# 기존 봇(app.py의 _handle_auto_response)과 동일한 기본값: 60초 쿨다운, 3% 확률.
# 카톡/디스코드 구분 없이 전역으로 공유된다 (기존 봇도 last_aesun_active_time이 전역 단일값이었음).
AUTO_REPLY_TRIGGER_KEYWORDS = _csv_ids(os.environ.get("AUTO_REPLY_TRIGGER_KEYWORDS", "아메하나,애순이,똑똑,안녕"))

# 자동화 알림으로 보고 봇이 아무 반응도 하지 않을 발신자 이름 (쉼표로 여러 개).
# 이름이 ".GAS"로 끝나는 발신자와 카톡 릴레이가 아닌 웹훅은 여기 없어도 자동으로 무시된다
# (cogs/chat.py의 _is_automation_message) - 봇 계정처럼 웹훅이 아닌 자동화를 추가할 때 쓴다.
GAS_WEBHOOK_NAMES = set(
    n.strip() for n in os.environ.get("GAS_WEBHOOK_NAMES", "4KHD_SNDER.GAS").split(",") if n.strip()
)
AUTO_REPLY_COOLDOWN_SEC = _int("AUTO_REPLY_COOLDOWN_SEC", 60)
AUTO_REPLY_PROBABILITY = float(os.environ.get("AUTO_REPLY_PROBABILITY", "0.03"))
# 호출어("하나야"/"애순아")로 부른 뒤 이 시간(초) 동안은 같은 사람이 호출어 없이 말해도 응답한다.
# 0이면 끈다(매번 호출어 필요).
CALL_FOLLOWUP_SEC = _int("CALL_FOLLOWUP_SEC", 300)

# --- LLM (LiteLLM proxy) ---
LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "")
LITELLM_API_KEY = os.environ.get("LITELLM_API_KEY", "")
LITELLM_MODEL = os.environ.get("LITELLM_MODEL", "")

# --- Image generation (AI Horde) ---
IMAGE_GEN_BACKEND = os.environ.get("IMAGE_GEN_BACKEND", "horde")
IMAGE_GEN_MAX_CONCURRENCY = _int("IMAGE_GEN_MAX_CONCURRENCY", 2)

HORDE_API_KEY = os.environ.get("HORDE_API_KEY", "")
HORDE_DEFAULT_MODEL = os.environ.get("HORDE_DEFAULT_MODEL", "Nova Anime XL")

# --- Storage paths (초기화 결정: 빈 상태로 시작) ---
CONVERSATION_DB_PATH = BASE_DIR / "storage" / "conversations.db"  # 대화 로그 (SQLite - 최근 맥락 조회용)
CONVERSATION_CONTEXT_LIMIT = _int("CONVERSATION_CONTEXT_LIMIT", 12)
VECTOR_DB_DIR = BASE_DIR / "storage" / "vector_db"
NICKNAME_DETECT_DIR = BASE_DIR / "storage" / "nickname_detect"  # 기존 check_and_update_nickname.py와 동일 용도
MONEY_DIR = BASE_DIR / "storage" / "money"
MCP_SERVERS_CONFIG_PATH = BASE_DIR / "config" / "mcp_servers.yaml"

# --- Redroid 패키지 감시 결과 알림 (cogs/redroid_watch.py) ---
# 실제 감시/삭제는 cron의 scripts/redroid_check_packages.sh가 하고, 변동이 있을 때 이 파일에
# 결과를 한 줄(JSON)씩 추가한다. 봇은 새 줄을 읽어서 아메하나 말투로 아래 채널에 알린다.
# REDROID_NOTIFY_CHANNEL_ID를 빈 값으로 두면 이 기능을 끈다.
REDROID_EVENTS_PATH = Path(os.environ.get("REDROID_EVENTS_PATH", "/mnt/redroid_watch/events.jsonl"))
REDROID_NOTIFY_CHANNEL_ID = _int("REDROID_NOTIFY_CHANNEL_ID", 591180628842774554)
REDROID_WATCH_STATE_PATH = BASE_DIR / "storage" / "redroid_watch_state.json"

# --- 포링푸드 (poring_food/ - 마법 판타지 세계 '오아시스 마을': 오아시스 마법도서관/별빛 환영극장/성벽 수비대, cogs/poring_food.py가 매시 실행) ---
# 원래 별도 cron 프로젝트(/mnt/poring_food)였는데 봇으로 합쳤다. LLM/카톡 브릿지는 봇 설정을 쓴다.
PORING_FOOD_ENABLED = os.environ.get("PORING_FOOD_ENABLED", "1") not in ("0", "false", "False", "")
# 서버 관리(부하 조절·응답 확인과 자동 복구·원고 입고 대기열·다운로드 에이전트·앱 업데이트)는 이야기와 따로 켠다 -
# PORING_FOOD_ENABLED=0(이야기 끔)이어도 SERVER_OPS_ENABLED=1(기본)이면 서버 관리는 돈다
SERVER_OPS_ENABLED = os.environ.get("SERVER_OPS_ENABLED", "1") not in ("0", "false", "False", "")
PORING_FOOD_RUN_MINUTE = _int("PORING_FOOD_RUN_MINUTE", 3)  # 매시 몇 분에 실행할지 (예전 cron: 매시 3분)
PORING_FOOD_DATA_DIR = Path(os.environ.get("PORING_FOOD_DATA_DIR", str(BASE_DIR / "poring_food" / "data")))
PORING_FOOD_STATE_DIR = Path(os.environ.get("PORING_FOOD_STATE_DIR", str(BASE_DIR / "storage" / "poring_food")))
# 방송(매시 일지) 전송 대상. 디스코드는 채널 ID(봇이 직접 올림)가 우선이고, 없으면 예전 웹훅 URL로 보낸다.
PORING_DISCORD_CHANNEL_ID = _int("PORING_DISCORD_CHANNEL_ID", 0)
# [신규] 포링푸드 LLM 에이전트(애순이/소라...)끼리 대화하는 채널 - 기본은 포링푸드 방송 채널과 같다
# [신규] 봇 토큰 없는 에이전트가 말할 채널 웹훅 URL (비우면 KAJE 봇 -> 아메하나 순으로 웹훅을 찾거나 만든다)
PORING_AGENT_WEBHOOK_URL = os.environ.get("PORING_AGENT_WEBHOOK_URL", "")
# 예전 회사 단톡방 채널 (PORING_ONE_CHANNEL=0일 때만 따로 쓴다)
PORING_GROUP_CHAT_CHANNEL_ID = _int("PORING_GROUP_CHAT_CHANNEL_ID", 1524285939365707868)
PORING_GROUP_WEBHOOK_URL = os.environ.get("PORING_GROUP_WEBHOOK_URL", "")
# [신규] 동네 단톡방 채널 - 비우면 에이전트 대화 채널에 "동네 단톡방" 머리줄을 붙여 같이 올린다
PORING_TOWN_CHAT_CHANNEL_ID = _int("PORING_TOWN_CHAT_CHANNEL_ID", 0)
PORING_AGENT_CHANNEL_ID = _int("PORING_AGENT_CHANNEL_ID", 0) or PORING_DISCORD_CHANNEL_ID
# [변경] 채널 하나로 통일 (오아시스 마을 새 시작) - 매시 일지/장면, 에이전트 대화, 기관/마을 통신방이 모두
# 에이전트 대화 채널(PORING_AGENT_CHANNEL_ID) 하나에 머리줄로 구분돼 올라간다. 예전처럼 나누려면 PORING_ONE_CHANNEL=0.
PORING_ONE_CHANNEL = os.environ.get("PORING_ONE_CHANNEL", "1") not in ("0", "false", "False", "")
if PORING_ONE_CHANNEL and PORING_AGENT_CHANNEL_ID:
    PORING_DISCORD_CHANNEL_ID = PORING_AGENT_CHANNEL_ID
    PORING_GROUP_CHAT_CHANNEL_ID = PORING_AGENT_CHANNEL_ID
    PORING_TOWN_CHAT_CHANNEL_ID = 0
PORING_DISCORD_WEBHOOK_URL = os.environ.get("PORING_DISCORD_WEBHOOK_URL", "")
PORING_KAKAO_ROOM_ID = os.environ.get("PORING_KAKAO_ROOM_ID", "")  # 예전 포링푸드 .env의 ROOM_ID
# LLM - 기본은 봇과 같은 LiteLLM. 포링푸드만 다른 모델을 쓰려면 지정 (예전 .env의 LLM_MODEL/SEARCH_MODEL)
PORING_LLM_MODEL = os.environ.get("PORING_LLM_MODEL", "") or LITELLM_MODEL
PORING_SEARCH_MODEL = os.environ.get("PORING_SEARCH_MODEL", "gemini-search")

# ---------------------------------------------------------------------------
# [신규] proxmox-village 마을 서버 중계 (cogs/village.py, poring_food/loadshed.py)
#   디스코드에서 캐릭터에게 말을 걸면 이 주소의 /api/ask 로 넘겨 답을 받아 오고,
#   부하 제어(loadshed)가 제한을 걸면 /api/event 로 '비서 → 담당' 업무지시 연출을 남긴다.
#   비우면 중계/연출이 모두 꺼진다(봇의 기존 동작에는 영향 없음).
# ---------------------------------------------------------------------------
VILLAGE_URL = os.environ.get("PROXMOX_VILLAGE_URL", "").rstrip("/")
VILLAGE_TIMEOUT = _int("PROXMOX_VILLAGE_TIMEOUT", 60)
# 답을 그 캐릭터인 척 웹훅으로 보낼지(채널에 '웹훅 관리' 권한 필요). 0이면 봇이 그냥 답한다.
VILLAGE_WEBHOOK = os.environ.get("PROXMOX_VILLAGE_WEBHOOK", "1") not in ("0", "false", "False", "")

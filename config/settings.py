"""
모든 설정값의 단일 진입점.
다른 모듈은 os.environ을 직접 읽지 말고 여기서 import해서 쓴다.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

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
# 보조 계정 키 목록 - 키마다 {KEY}_BOT_TOKEN / {KEY}_BOT_ACTIVITY 를 읽는다 (애순이는 항상 포함).
SIDE_BOT_KEYS = os.environ.get("SIDE_BOT_KEYS", "aesun")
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

# ---------------------------------------------------------------------------
# [신규] proxmox-village 마을 서버 중계 (cogs/village.py, /마을)
#   디스코드에서 캐릭터에게 말을 걸면 이 주소의 /api/ask 로 넘겨 답을 받아 온다(대화만, 시스템 제어 없음).
#   비우면 중계가 꺼진다.
# ---------------------------------------------------------------------------
VILLAGE_URL = os.environ.get("PROXMOX_VILLAGE_URL", "").rstrip("/")
VILLAGE_TIMEOUT = _int("PROXMOX_VILLAGE_TIMEOUT", 60)
# 답을 그 캐릭터인 척 웹훅으로 보낼지(채널에 '웹훅 관리' 권한 필요). 0이면 봇이 그냥 답한다.
VILLAGE_WEBHOOK = os.environ.get("PROXMOX_VILLAGE_WEBHOOK", "1") not in ("0", "false", "False", "")
# 반대 방향: 마을의 '디스코드봇' 주민에게 건 말을 받는 입구 (core/village_server.py). 토큰이 비면 열지 않는다.
# 마을 쪽 PROXMOX_VILLAGE_BOT_TOKEN 과 같은 값을 넣는다.
VILLAGE_CHAT_TOKEN = os.environ.get("VILLAGE_CHAT_TOKEN", "").strip()
VILLAGE_CHAT_HOST = os.environ.get("VILLAGE_CHAT_HOST", "").strip() or "127.0.0.1"
VILLAGE_CHAT_PORT = _int("VILLAGE_CHAT_PORT", 8771)

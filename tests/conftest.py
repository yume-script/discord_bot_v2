"""
테스트 공통 설정 - 진짜 디스코드/LLM 없이 돌린다.

- 상태 폴더를 임시 폴더로 바꾸고(LLM 사용량 DB·머니), 테스트마다 비운다.
"""
import os
import shutil
import sys
import tempfile

_STATE = tempfile.mkdtemp(prefix="bot_test_")
os.environ.setdefault("DISCORD_BOT_TOKEN", "test")
os.environ["LLM_USAGE_DB_PATH"] = os.path.join(_STATE, "llm_usage.db")
os.environ.setdefault("LITELLM_API_KEY", "test")
os.environ.setdefault("LITELLM_BASE_URL", "http://llm.invalid")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    """테스트마다 빈 상태에서 시작한다."""
    for name in os.listdir(_STATE):
        path = os.path.join(_STATE, name)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    from core import game_engine  # 미니게임 머니도 임시 폴더로
    game_engine.money_system.base_dir = os.path.join(_STATE, "money")
    os.makedirs(game_engine.money_system.base_dir, exist_ok=True)
    yield


@pytest.fixture
def state_dir():
    return _STATE

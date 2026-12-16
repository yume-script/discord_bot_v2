"""
서버 조절(부하 줄이기) - 「집스거리 서버 관리 가이드 v1.0」의 단계 방식 (0~5단계, 재생 여부에 따라 기준 두 벌).

목표 위계 (절대 바뀌지 않는다):
 1) 영상 재생(Plex/YM_PLAYER/SHYNI)과 책·웹툰 열람(북오아시스)이 끊기거나 느려지지 않는다 - 절대 목표.
 2) 보는 사람이 있을 때만: 부하 지수를 95% 아래로 - 1번을 지키는 안전선.
 3) 자료(웹툰/책)를 최대한 많이 DB에 올리고 영상 인코딩·입고를 최대한 빨리 끝낸다 - 1·2번이 허락하는 만큼.
    아무도 안 볼 때(재생 0)는 CPU 100%도 정상이다: 지수에서 CPU를 빼고 메모리·I/O 압박만 본다(idle_index) -
    그래서 CPU만 바쁜 동안은 경보·늦추기·회의가 없다. 재생이 시작되면 그 분부터 재생 중 기준(CPU 포함)으로 바로 돌아간다.
    재생 중에도 짐꾼(bookoasis_assistant)은 끄지 않고 4단계(85%)부터 늦추기만 한다(진행 중인 회차는 끝까지 올라가게).

안전장치:
- PROTECTED(티어 S 시청 경로 + 금고/통신망)는 설정에 적혀 있어도 절대 안 건드린다 - 도구 자체를 안 만든다.
  bookoasis/bookoasis_mariadb/bookoasis_redis, Plex(스캐너 포함), Tautulli(시청 집계), shyni, YM_PLAYER, flaskfarm(IPTV 경로라 컨테이너 단위 금지),
  rclone 마운트, vaultwarden, litellm.
- 모든 조치는 되돌릴 수 있고(원래 값 기록), ttl이 지나면 부하와 상관없이 되돌린다. 복구는 조치의 역순.
- 이 기능이 직접 한 것만 되돌린다 (원래 꺼져 있던 컨테이너는 안 켠다). 못 재면 아무것도 안 한다.

부하 지수 = max(CPU us+sy+irq+steal (nice 제외 - nice된 작업은 바로 양보하므로), 메모리 사용 %, I/O 압박 PSI some avg10).
재생 중 CPU는 "재생 쪽 서비스가 CPU를 기다리는 정도"로 본다 (SVC_UNITS, 기본 plexmediaserver·ym_player의 cgroup cpu.pressure some avg60,
  + SVC_CONTAINERS 도커 컨테이너 bookoasis(책·웹툰 열람)·flaskfarm(IPTV)의 docker-<id>.scope, io.pressure도 같이):
  서버 전체 CPU %(호스트 포함)는 백그라운드(인코딩·웹툰·바이러스 검사)가 남는 CPU를 다 써도 100%로 나와서, 재생이 멀쩡한데도
  경보가 늘 5단계였다(웹툰·채우기까지 계속 묶임). 재생 서비스의 압박 5/10/20/30/40% = 1~5단계(PORING_LOADSHED_STAGES_SVC) -
  지수 칸에는 재생 중 기준(65/70/75/85/90)으로 바꿔 넣는다. 서비스 압박을 못 읽으면(cgroup v1·권한) 예전처럼 CPU %.
  호스트(zeeps) CPU는 원인 가리기에만 쓰고 지수에는 메모리·I/O만 넣는다.
  지금 보고 있는 종류가 쓰는 것만 넣는다 (SVC_WHEN, PORING_LOADSHED_SVC_WHEN): Plex 재생 -> plexmediaserver·gds2(rclone 마운트,
  호스트 village-ctl probe), YM_PLAYER 텔레그램·IPTV·팟캐스트 -> ym_player, IPTV -> flaskfarm, 북오아시스 -> bookoasis·rclone-zeeps-member.
  보지 않는 쪽의 백그라운드 작업(flaskfarm 내려받기, Plex 스캔 등)이 CPU를 기다려도 단계를 올리지 않는다.
- rclone rc: --rc-user/--rc-pass로 띄웠으면 PORING_LOADSHED_RCLONE_RC_USER/_PASS (fill.py도 같이 씀).
  호스트 village-mover(스테이징 -> 드라이브 업로드)는 village-ctl "stage N"이 그 업로드의 rc로 2~3단계 2M, 4단계~ 512k로 늦춘다.
- 서버별로 매분 잰다: etc = 이 서버 /proc, plex01 = `ssh <host>`. PORING_LOADSHED_ZEEPS_SSH가 있으면 호스트(zeeps)도 재서
  두 서버 지수에 같이 반영한다(호스트 부하는 모든 CT에 걸리므로). 부하의 원인도 호스트 기준으로 가린다: 호스트의
  village-ctl.sh "top"(게스트별·프로세스별 CPU)으로 모든 게스트(다른 CT/VM 포함)와 호스트 자체를 본다 (loadcause.host_procs).
- 단계는 최근 5분 평균으로 정한다 (1분만 튀면 관찰만). 단 재생 중(Plex/YM_PLAYER)이면 최근 1분 값으로 바로 정하고 1분마다
  한 단계씩 올린다(PORING_LOADSHED_PLAY_AVG_MIN / _PLAY_UP_MIN) - 시청이 먼저라 5분 기다리지 않는다. 기준은 재생 여부로 두 벌:
  재생 없음 70/75/80/93/96% = 1~5단계 (PORING_LOADSHED_STAGES) - 아무도 안 볼 땐 짐꾼을 93%까지 그대로 둔다,
  재생 중   65/70/75/85/90% = 1~5단계 (PORING_LOADSHED_STAGES_PLAY) - 볼 때는 시청이 먼저라 더 일찍 양보.
  재생 여부는 Plex 세션 + YM_PLAYER /api/activity(텔레그램/IPTV·라디오 중계/팟캐스트, PORING_YMPLAYER_URL/_TOKEN)
  + 북오아시스 지금 쓰는 사람(bookoasis MCP get_active_users - 책·웹툰 읽기·TTS·오디오북·영상, 2분마다)으로 본다. PSI(cpu>10, io>10, memory>1)가 있으면 한 단계 올린다.
- 한 번에 한 단계씩 올리고(5분 간격, 재생 중 1분), 평균이 5단계 기준(96%, 재생 중 90%) 이상이면 바로 5단계.
- 내릴 때는 10분 평균이 지금 단계 기준보다 3%p 낮아야 한 단계 내린다 (히스테리시스).

단계별 조치 (STAGE_PLAN, .env로 바꿈 - 보호 목록은 못 넘는다):
- 1단계~: 놀고 있는(CPU < IDLE_CPU %) 희생 가능 컨테이너 정지 - 기본 etc docker-warproxy. ttl STOP_TTL_H.
- 4단계~: 짐꾼 bookoasis_assistant.service CPUWeight 30, 5단계면 15 (끄지 않음). ttl SLOW_TTL_H.
  재생 중이고 그 재생이 버벅일 때만 (Plex 버퍼링 또는 변환 속도 < 1.0, 10분 유지) - 아무도 안 보거나 잘 나오면 짐꾼은 그대로.
          rclone 업로드만 대역폭 제한(PORING_LOADSHED_RCLONE_RC가 있을 때, rate=5M:off - 읽기/재생은 안 막는다).
- 5단계 또는 지수 95% 초과: 채널에 ⚠️ 경고.
- 바이러스 검사(ClamAV, 호스트 zeeps): PORING_LOADSHED_ZEEPS_SSH가 있으면 매분 호스트의 scripts/zeeps/village-ctl.sh에 "stage N"을 보낸다
  (봇 키는 authorized_keys command=로 이 스크립트에 묶여 probe/stage/status 말고는 못 한다). 호스트는
  /run/village/stage를 쓰고(가이드 6.3 게이트 - 방역/정비 타이머가 ExecCondition으로 읽고 스스로 건너뜀),
  1단계~ 바이러스 검사 CPUQuota 25%, 2단계~ 돌고 있는 정기 스캔(risk/deep) 중단, 0단계면 60%로. 실시간 감시(malware-watch)는 유지.
- CT 안의 바이러스 검사(plex01 clamav-risk-scan.service, PORING_LOADSHED_PLEX01_SCAN): 호스트 것과 같은 규칙을 그 CT에 ssh로 건다
  (1단계~ CPUQuota 25%·CPUWeight 5, 2단계~ 돌고 있으면 중단, 0단계면 60%·100). 단계는 서버들 중 가장 높은 단계.

부하 대책 회의 (PORING_LOADSHED_COUNCIL, 기본 켬): 경보가 COUNCIL_STAGE(2)단계 이상으로 오르면 (30분에 한 번)
- 담당자들이 자기 시설이 부하에 얼마나 원인인지 숫자로 보고한다 - 서버 담당(권지아: 호스트 전체에서 CPU를 쓰는 곳),
  원인을 맡은 담당(웹툰=원고 운반·서가, 입고=배급소·업로드, 재생=시청·송출, 보안 점검), 시청 담당(소라: 지금 재생·버벅임).
- 대표 애순이가 보고를 듣고 지시한다: 원인을 만든 쪽을 지금 늦출지(slow) 지켜볼지. 이 지시가 실제 조치를 바꾼다 (directive):
  늦추라고 하면 재생이 버벅이기를 기다리지 않고 한 단계 일찍, 재생이 없어도 4단계부터 그 원인(짐꾼/업로드)을 늦춘다.
  지켜보라고 하면 원인 때문에 미리 늦추지 않는다 (버벅이면 늦추는 기본 규칙은 그대로). 지시는 DIRECTIVE_HOLD_MIN(60분) 동안.
- 지시가 할 수 있는 것은 여기까지다 - 보호 목록(시청 경로)·ttl·복구 순서는 지시로도 못 넘는다. 회의가 실패하면 예전 자동 규칙대로.
- 회의는 매분 측정과 따로 돈다 (LLM이 몇 분 걸려도 측정·조치는 멈추지 않는다). 지시는 loadshed_directive.json에.

이야기: 서버 관리자 권지아(ACTOR)가 서버 경보 단계를 올리고 내리며, 짐 나르는 자동화 봇의 리소스 흐름을 좁히고 출입구 초소 불을 잠시 끈다.
facilities.py는 이 기능이 끈 컨테이너를 "불 꺼짐" 사고로 치지 않는다 (quiet_names). raids 위험도는 max_cpu()(가장 높은 지수).
봇(cogs/poring_food.py load_guard)이 CHECK_SEC(60초)마다 step()을 부르고, 한 일이 있으면 바로 notify, 잠금 안에서 reflect.
저장: storage/poring_food/loadshed.json {"hosts": {서버: {"samples": [[시각, 지수, psi]], "stage", "stage_at", "shed": {이름: 시각},
"throttled": {키: {...}}, "restored": {키: 시각}, "last_cpu"(=지수), "at", "playing"}}, "log": [...]}
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from datetime import datetime, timedelta

from . import loadcause
from .clock import now_kst
from ._log import pf_print as print  # print()를 봇 로그로 (systemd에서 stdout 버퍼링 방지)
from .config import STATE_DIR

ENABLED = os.getenv("PORING_LOADSHED", "1") not in ("0", "false", "False", "")
DRY_RUN = os.getenv("PORING_LOADSHED_DRY", "0") not in ("0", "false", "False", "")   # 1이면 하는 척만 (로그만)
CHECK_SEC = 60
def _levels(env: str, default: str) -> list[float]:
    vals = sorted(float(x) for x in os.getenv(env, default).split(",") if x.strip())
    return vals if len(vals) == 5 else sorted(float(x) for x in default.split(","))


STAGES = _levels("PORING_LOADSHED_STAGES", "70,75,80,93,96")            # 재생 없을 때 1~5단계 시작 지수
STAGES_PLAY = _levels("PORING_LOADSHED_STAGES_PLAY", "65,70,75,85,90")  # 재생 중일 때
STAGES_SVC = _levels("PORING_LOADSHED_STAGES_SVC", "5,10,20,30,40")       # 재생 중: 재생 서비스 CPU 압박(%) 1~5단계
STAGES_MEM = _levels("PORING_LOADSHED_STAGES_MEM", "85,88,91,94,97")     # 메모리 사용 %(MemAvailable 기준) 1~5단계
SVC_ALARM = float(os.getenv("PORING_LOADSHED_SVC_ALARM", "20") or 20)    # 재생 서비스 압박 avg10이 이만큼이면 지연 경보(+1단계)
TOP = len(STAGES)
DOWN_GAP = 3.0                              # 내릴 때 기준보다 이만큼 더 낮아야 (단계 간격이 4%p라)
UP_EVERY_MIN = 5                            # 한 단계 올린 뒤 다음 단계까지 (조치 효과 검증 시간)
DOWN_MIN = 10                               # 낮은 값이 이만큼 이어져야 한 단계 내림
AVG_MIN = 5                                 # 단계 판단은 최근 5분 평균 (재생 없을 때)
AVG_MIN_PLAY = int(os.getenv("PORING_LOADSHED_PLAY_AVG_MIN", "1"))      # 재생 중(Plex/YM_PLAYER)엔 최근 1분 값으로 바로
UP_EVERY_MIN_PLAY = int(os.getenv("PORING_LOADSHED_PLAY_UP_MIN", "1"))  # 재생 중엔 1분마다 한 단계씩 올릴 수 있다
ALERT = 95.0
IDLE_CPU = float(os.getenv("PORING_LOADSHED_IDLE_CPU", "5"))
STOP_TTL_H = float(os.getenv("PORING_LOADSHED_MAX_OFF_HOURS", "6"))
SLOW_TTL_H = float(os.getenv("PORING_LOADSHED_SLOW_HOURS", "2"))
COOLDOWN_MIN = 30
KEEP_SAMPLES = 40
TIMEOUT = 25
ACTOR = "권지아"
NAME = "💠 서버 조절"
LOADSHED_PATH = os.path.join(STATE_DIR, "loadshed.json")
UNIT_WEIGHT = {4: 30, 5: 15}                # 짐꾼 CPUWeight (기본 100) - 끄지 않고 늦춘다
RCLONE_RATE = os.getenv("PORING_LOADSHED_RCLONE_RATE", "5M:off")   # 업로드:다운로드 - 다운로드(재생)는 off(제한 없음)

_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]*$")   # 컨테이너/서비스 이름 (명령에 들어가서 검사)
_SAFE_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:[0-9]+)?$")

# 티어 S(시청 경로) + 특별 보호 - 어떤 단계, 어떤 설정에서도 정지/강등하지 않는다
PROTECTED = {"bookoasis", "bookoasis_mariadb", "bookoasis_redis", "flaskfarm", "shyni", "tautulli", "plex", "plexmediaserver",
             "plexmediaserver.service", "ym_player", "vaultwarden", "litellm-proxy", "litellm-db", "gds2.service",
             "pve-cluster.service", "docker.service", "containerd.service"}
_PROTECTED_PREFIX = ("plex", "tautulli", "rclone", "litellm", "vaultwarden", "ym_player", "ym-player", "shyni", "bookoasis_mariadb",
                     "bookoasis_redis", "mariadb", "mysql", "redis", "nginx", "pve")


def protected(name: str) -> bool:
    n = (name or "").strip().lower()
    return n in PROTECTED or n.startswith(_PROTECTED_PREFIX)


def _watch_names(env: str, default: str) -> list[str]:
    """읽기만 할 서비스 이름 (재생 서비스 압박) - 보호 대상이어도 그대로 둔다 (아무 조치도 안 하므로)."""
    return [n.strip() for n in os.getenv(env, default).split(",") if _SAFE.match(n.strip())]


def _names(env: str, default: str) -> list[str]:
    """"docker-warproxy, x" -> 안전한 이름만, 보호 대상은 뺀다 (로그로 알림)."""
    out = []
    for n in os.getenv(env, default).split(","):
        n = n.strip()
        if not _SAFE.match(n):
            continue
        if protected(n):
            print(f"[서버 조절] {env}의 {n}은(는) 시청 경로/보호 대상이라 조치 목록에서 뺐다")
            continue
        out.append(n)
    return out


def _url(env: str) -> str:
    u = os.getenv(env, "").strip().rstrip("/")
    return u if _SAFE_URL.match(u) else ""


# 서버 -> ssh 대상("" = 이 봇이 도는 서버)
#  stop:  1단계부터 놀고 있으면 내려도 되는 희생 가능(티어 B) 컨테이너
#  units: 4단계부터 늦출 systemd 서비스(티어 A 짐꾼) - CPUWeight 30(4단계)/15(5단계), 끄지 않는다
#  rclone: 4단계부터 업로드만 대역폭 제한할 rclone rc 주소 (예: http://192.168.0.10:5276)
HOSTS = {
    "etc": {"ssh": "", "docker_mcp": os.getenv("PORING_DOCKER_ETC_MCP_SERVER", "docker_local"),
            "stop": _names("PORING_LOADSHED_ETC", "docker-warproxy"), "units": _names("PORING_LOADSHED_ETC_UNITS", ""),
            "rclone": ""},
    "plex01": {"ssh": os.getenv("PORING_LOADSHED_PLEX_SSH", "192.168.0.31"),
               "docker_mcp": os.getenv("PORING_DOCKER_PLEX_MCP_SERVER", "docker_bookoasis"),
               "stop": _names("PORING_LOADSHED_PLEX01", ""),
               "units": _names("PORING_LOADSHED_PLEX01_UNITS", "bookoasis_assistant.service"),
               # 재생 쪽 서비스 (이 서비스들이 CPU를 기다리는 정도로 재생 중 단계를 정한다)
               "svc": _watch_names("PORING_LOADSHED_SVC_UNITS", "plexmediaserver.service,ym_player.service"),
               # 시청 경로인 도커 컨테이너도 같이 (책·웹툰 열람 = bookoasis, IPTV 중계 = flaskfarm)
               "svc_docker": _watch_names("PORING_LOADSHED_SVC_CONTAINERS", "bookoasis,flaskfarm"),
               # 이 CT 안에서 도는 바이러스 검사 (호스트 village-ctl은 호스트 것만 조절한다) - 호스트와 같은 규칙으로
               "scan": _names("PORING_LOADSHED_PLEX01_SCAN", "clamav-risk-scan.service,clamav-deep-scan.service"),
               "rclone": _url("PORING_LOADSHED_RCLONE_RC")},
}
ZEEPS_SSH = os.getenv("PORING_LOADSHED_ZEEPS_SSH", "").strip()      # 호스트(zeeps) 지수도 같이 볼 때 (읽기만)
STAGE_SSH = os.getenv("PORING_LOADSHED_STAGE_SSH", ZEEPS_SSH).strip()   # village-ctl.sh가 있는 호스트 (기본 = ZEEPS_SSH)
STOP_STAGE = 1
SLOW_STAGE = 4                  # 짐꾼(자료 등록)은 4단계(재생 중 85%)부터, 재생이 버벅일 때만 늦춘다
STRUGGLE_HOLD_MIN = 10          # 버벅임을 한 번 보면 이만큼은 버벅이는 것으로 (깜빡깜빡 풀었다 걸었다 하지 않게)


def _load() -> dict:
    try:
        with open(LOADSHED_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    os.makedirs(os.path.dirname(LOADSHED_PATH), exist_ok=True)
    tmp = LOADSHED_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, LOADSHED_PATH)


# ===================================================================== 재기 / 명령
def _ssh_of(host: str) -> str:
    return ZEEPS_SSH if host == "zeeps" else HOSTS[host]["ssh"]


def _cmd(host: str, args: list[str]) -> list[str]:
    ssh = _ssh_of(host)
    if not ssh:
        return args
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", ssh, " ".join(args)]


def _sh(host: str, script: str) -> str | None:
    """셸 한 줄 실행 (이 서버면 sh -c, 아니면 ssh 원격 셸)."""
    return _run(host, [script] if _ssh_of(host) else ["sh", "-c", script])


def _run(host: str, args: list[str]) -> str | None:
    """명령 실행 -> 표준 출력 (실패하면 None)."""
    try:
        p = subprocess.run(_cmd(host, args), capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"[서버 조절] {host} 명령 실패: {' '.join(args)[:60]} - {e!r}"[:200])
        return None
    if p.returncode != 0:
        print(f"[서버 조절] {host} 명령 실패({p.returncode}): {' '.join(args)[:60]} - {p.stderr.strip()[:120]}")
        return None
    return p.stdout


def parse_stat(line: str) -> tuple[int, int, int] | None:
    """/proc/stat 첫 줄 -> (전체, 쉰 시간, 바쁜 시간 - nice/iowait 제외)."""
    parts = line.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    nums = [int(x) for x in parts[1:9]] + [0] * 8
    user, nice, system, idle, iowait, irq, softirq, steal = nums[:8]
    return sum(nums[:8]), idle + iowait, user + system + irq + softirq + steal


def cpu_from(a: str, b: str) -> float | None:
    """전체 CPU 사용률 (nice 포함 - 표시용)."""
    x, y = parse_stat(a), parse_stat(b)
    if not x or not y or y[0] <= x[0]:
        return None
    return round(100.0 * (1 - (y[1] - x[1]) / (y[0] - x[0])), 1)


def busy_from(a: str, b: str) -> float | None:
    """지수용 CPU = us+sy+irq+steal (nice된 작업은 바로 양보하므로 위험으로 안 센다)."""
    x, y = parse_stat(a), parse_stat(b)
    if not x or not y or y[0] <= x[0]:
        return None
    return round(100.0 * (y[2] - x[2]) / (y[0] - x[0]), 1)


def parse_mem(text: str) -> float | None:
    vals = {}
    for line in (text or "").splitlines():
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable") and v.split():
            vals[k] = int(v.split()[0])
    if vals.get("MemTotal") and "MemAvailable" in vals:
        return round(100.0 * (1 - vals["MemAvailable"] / vals["MemTotal"]), 1)
    return None


def parse_psi(line: str) -> float | None:
    """'some avg10=1.23 avg60=... ' -> 1.23."""
    m = re.search(r"some\s+avg10=([0-9.]+)", line or "")
    return float(m.group(1)) if m else None


_PROBE = ("head -1 /proc/stat; sleep 1; head -1 /proc/stat; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo; "
          "for r in cpu io memory; do printf 'psi_%s ' $r; head -1 /proc/pressure/$r 2>/dev/null || echo; done")


def svc_probe(units: list[str], containers: list[str] | tuple = ()) -> str:
    """재생 서비스의 cgroup cpu.pressure·io.pressure를 읽는 셸 (cgroup v2).
    units: systemd 서비스 (systemd의 ControlGroup -> 없으면 system.slice 아래).
    containers: 도커 컨테이너 이름 -> 'docker-<이름>'으로 (system.slice/docker-<id>.scope, 없으면 /docker/<id>)"""
    safe = [u for u in units if re.fullmatch(r"[A-Za-z0-9_.@-]+", u)]
    cons = [c for c in containers if re.fullmatch(r"[A-Za-z0-9_.-]+", c)]
    out = ""
    if cons:
        out += ("; for c in " + " ".join(cons) + "; do id=$(docker inspect -f '{{.Id}}' $c 2>/dev/null); d=; "
                "for x in /sys/fs/cgroup/system.slice/docker-$id.scope /sys/fs/cgroup/docker/$id; do "
                "[ -n \"$id\" ] && [ -r $x/cpu.pressure ] && d=$x && break; done; "
                "printf 'svc_docker-%s ' $c; { [ -n \"$d\" ] && head -1 $d/cpu.pressure; } || echo; "
                "printf 'svcio_docker-%s ' $c; { [ -n \"$d\" ] && head -1 $d/io.pressure; } || echo; done")
    if not safe:
        return out
    # systemd가 아는 cgroup 경로를 먼저 (안 돌면 비어 있음 -> system.slice 아래로). 루트 cgroup은 절대 안 읽는다
    # cpu.pressure -> svc_<unit>, io.pressure -> svcio_<unit>
    return out + ("; for u in " + " ".join(safe) + "; do "
            "cg=$(systemctl show -p ControlGroup --value $u 2>/dev/null); d=/sys/fs/cgroup/system.slice/$u; "
            "[ -n \"$cg\" ] && [ \"$cg\" != / ] && [ -r /sys/fs/cgroup$cg/cpu.pressure ] && d=/sys/fs/cgroup$cg; "
            "printf 'svc_%s ' $u; head -1 $d/cpu.pressure 2>/dev/null || echo; "
            "printf 'svcio_%s ' $u; head -1 $d/io.pressure 2>/dev/null || echo; done")


def parse_psi_avg(line: str, key: str) -> float | None:
    some = (line or "").split("full", 1)[0]          # 'some ...' 줄만 (full 줄이 붙어 와도)
    m = re.search(r"\b" + key + r"=([0-9.]+)", some) if "some" in some else None
    return float(m.group(1)) if m else None


def _scale(p: float, levels: list[float], table: list[float]) -> float:
    """levels(1~5단계 경계)의 값 p를 table(지수 칸의 1~5단계 경계)에 선형으로 옮긴다"""
    xs, ys = [0.0, *levels, 100.0], [0.0, *table, 100.0]
    for i in range(1, len(xs)):
        if p <= xs[i]:
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            return round(y0 + (y1 - y0) * (p - x0) / ((x1 - x0) or 1), 1)
    return 100.0


def svc_index(svc: dict | None) -> float | None:
    """재생 서비스 압박(%, 서비스들의 CPU·I/O avg60 중 가장 큰 값) -> 재생 중 지수 칸의 값 (STAGES_SVC -> STAGES_PLAY).
    서비스 압박을 못 읽었으면 None"""
    vals = [x for v in (svc or {}).values() if isinstance(v, dict) for x in (v.get("avg60"), v.get("io60")) if x is not None]
    return _scale(max(vals), STAGES_SVC, STAGES_PLAY) if vals else None


# 서비스·컨테이너·rclone 마운트 -> 그것을 쓰는 재생 종류 (그 종류를 보고 있을 때만 서비스 지수에 넣는다).
# 종류: plex(Plex 세션 - Plex 앱·YM_PLAYER의 Plex), ymp(YM_PLAYER 텔레그램·IPTV·팟캐스트), live(IPTV·라디오 중계), book(북오아시스)
SVC_WHEN_DEFAULT = ("plexmediaserver.service=plex,ym_player.service=ymp,docker-bookoasis=book,docker-flaskfarm=live,"
                    "gds2.service=plex,rclone-zeeps-member.service=book")


def _svc_when() -> dict[str, set[str]]:
    out = {}
    for part in os.getenv("PORING_LOADSHED_SVC_WHEN", SVC_WHEN_DEFAULT).split(","):
        name, _, kinds = part.strip().partition("=")
        if name and kinds:
            out[name] = {k.strip() for k in kinds.split("|") if k.strip()}
    return out


SVC_WHEN = _svc_when()


def svc_watched(svc: dict | None, kinds: dict | None) -> dict:
    """지금 보고 있는 종류가 쓰는 것만 (종류별 재생 수를 모르면 전부, 목록에 없는 이름은 늘).
    한 종류만 모를 때(예: 북오아시스 읽는 사람 수를 못 받음 - None)도 그 종류가 쓰는 것은 넣는다 (모르면 안전하게).
    예: 아무도 IPTV를 안 보면 flaskfarm이 CPU를 기다려도(다른 작업) 지수에 넣지 않는다"""
    svc = svc or {}
    if not kinds:
        return dict(svc)

    def on(k):
        v = kinds.get(k)
        return v is None or v > 0
    return {n: v for n, v in svc.items() if n not in SVC_WHEN or any(on(k) for k in SVC_WHEN[n])}


def svc_alarm(svc: dict | None) -> bool:
    return any(max(v.get("avg10") or 0, v.get("io10") or 0) >= SVC_ALARM for v in (svc or {}).values() if isinstance(v, dict))


def mem_index(probe: dict | None, table: list[float]) -> float | None:
    """메모리 사용 % -> 지수 칸 (STAGES_MEM -> table). 리눅스는 남는 메모리를 캐시·RAM 디스크로 쓰므로 75%쯤은 정상 -
    85%부터 단계로 친다. 정말 모자라면 메모리 압박(PSI memory)이 경보로 따로 잡는다."""
    mem = (probe or {}).get("mem")
    return None if mem is None else _scale(mem, STAGES_MEM, table)


def parse_probe(out: str) -> dict | None:
    """_PROBE 출력 -> {"cpu"(nice 포함), "busy", "mem", "psi": {cpu, io, memory}, "index", "svc": {서비스: {avg10, avg60}}}."""
    lines = (out or "").strip().splitlines()
    stats = [ln for ln in lines if ln.startswith("cpu ")]
    if len(stats) < 2:
        return None
    busy, mem = busy_from(stats[0], stats[1]), parse_mem("\n".join(lines))
    if busy is None:
        return None
    psi, svc = {}, {}
    for ln in lines:
        if ln.startswith("psi_"):
            kind, _, rest = ln[4:].partition(" ")
            psi[kind] = parse_psi(rest)
        elif ln.startswith("svc_"):
            unit, _, rest = ln[4:].partition(" ")
            a10, a60 = parse_psi_avg(rest, "avg10"), parse_psi_avg(rest, "avg60")
            if a60 is not None:
                svc.setdefault(unit, {}).update({"avg10": a10, "avg60": a60})
        elif ln.startswith("svcio_"):
            unit, _, rest = ln[6:].partition(" ")
            a10, a60 = parse_psi_avg(rest, "avg10"), parse_psi_avg(rest, "avg60")
            if a60 is not None:
                svc.setdefault(unit, {}).update({"io10": a10, "io60": a60})
    io = psi.get("io")
    index = max(v for v in (busy, mem, io) if v is not None)
    return {"cpu": cpu_from(stats[0], stats[1]), "busy": busy, "mem": mem, "psi": psi, "index": round(index, 1),
            "raw": stats[1], "svc": svc}


def smooth(probe: dict | None, store: dict, stamp: str, since: str) -> dict | None:
    """CPU를 1초 순간값 대신 '지난 측정부터 지금까지'(보통 1분) 평균으로 바꾼다 - 1초짜리는 44%와 99%를 오가서
    단계가 출렁이고 못 내려왔다. store에 마지막 /proc/stat 줄을 둔다. 지난 줄이 since보다 오래됐으면 1초 값 그대로."""
    if not probe or not probe.get("raw"):
        return probe
    prev, prev_at = store.get("raw"), store.get("raw_at", "")
    store["raw"], store["raw_at"] = probe["raw"], stamp
    busy = busy_from(prev, probe["raw"]) if prev and prev_at >= since else None
    if busy is None:
        return probe
    io = (probe.get("psi") or {}).get("io")
    index = max(v for v in (busy, probe.get("mem"), io) if v is not None)
    return {**probe, "busy": busy, "cpu": cpu_from(prev, probe["raw"]), "index": round(index, 1)}


def parse_stats(out: str) -> dict[str, float]:
    """`docker stats --no-stream --format '{{.Name}}\\t{{.CPUPerc}}'` -> {이름: CPU %} (도는 것만 나온다)."""
    res = {}
    for line in (out or "").splitlines():
        name, _, pct = line.strip().partition("\t")
        try:
            res[name.strip()] = float(pct.strip().rstrip("%"))
        except ValueError:
            continue
    return res


YMPLAYER_URL = os.getenv("PORING_YMPLAYER_URL", "").strip().rstrip("/")   # 예: http://192.168.0.31:8899
YMPLAYER_TOKEN = os.getenv("PORING_YMPLAYER_TOKEN", "").strip()            # ym_player의 MP_ACTIVITY_TOKEN


YM_KINDS = ("plex", "telegram", "live", "podcast")


def ym_streams(act: dict | None) -> int:
    """YM_PLAYER 재생 중 Plex 세션으로는 안 잡히는 것: 텔레그램 + IPTV·라디오 + 팟캐스트 (Plex는 Plex 세션으로 센다)"""
    act = act or {}
    return act.get("telegram", 0) + act.get("live", 0) + act.get("podcast", 0)


def ymplayer_activity(get=None) -> dict | None:
    """YM_PLAYER /api/activity -> {"plex", "telegram", "live", "podcast"(재생 수), "stalls", "retries"(최근 5분 끊김/재연결 합계)} (숫자만).
    안 켰거나 못 받으면 None."""
    if not (YMPLAYER_URL and YMPLAYER_TOKEN):
        return None
    try:
        if get is None:
            import requests
            res = requests.get(f"{YMPLAYER_URL}/api/activity", headers={"X-Activity-Token": YMPLAYER_TOKEN}, timeout=5)
            body = res.json() if res.status_code == 200 else None
        else:
            body = get()
        by = (body or {}).get("by") if isinstance(body, dict) else None
        if not isinstance(by, dict):
            return None
        # podcast: YM_PLAYER가 중계하는 팟캐스트 듣기 (예전 ym_player는 이 키가 없어 0)
        out = {k: int(by.get(k, 0) or 0) for k in YM_KINDS}
        # ym_player 1.1.52~: 최근 window초(5분) 동안 끊김(stalls)/재연결(retries) 횟수 - 종류별 {plex, telegram, live, podcast}
        for key in ("stalls", "retries"):
            got = body.get(key) if isinstance(body.get(key), dict) else {}
            out[key] = sum(int(got.get(k, 0) or 0) for k in YM_KINDS)
        return out
    except Exception:  # noqa: BLE001
        return None


def ymplayer_playing(get=None) -> int | None:
    """YM_PLAYER가 지금 중계 중인 텔레그램/IPTV·라디오/팟캐스트 스트림 수. 안 켰거나 못 받으면 None.
    Plex 재생은 Plex 세션으로도 잡히니 여기선 그 밖의 것만 더한다 (두 번 세지 않게)."""
    by = ymplayer_activity(get)
    return None if by is None else ym_streams(by)


_PLEX_KIND = {"movie": "영화", "episode": "드라마/시리즈", "track": "음악", "clip": "영상"}


def watching(plex_sessions=None, ym=None) -> dict:
    """[스레드에서] 지금 보는 중인 것 - 숫자만 (제목/계정 없음).
    {"plex": 수|None, "plex_kinds": {종류: 수}, "ym": {"plex", "telegram", "live"}|None, "total": 수|None}"""
    if plex_sessions is None:
        try:
            from . import plex_api
            plex_sessions = plex_api.sessions() if plex_api.enabled() else None
        except Exception:  # noqa: BLE001
            plex_sessions = None
    if ym is None:
        ym = ymplayer_activity()
    kinds = {}
    for x in plex_sessions or []:
        k = _PLEX_KIND.get(x.get("media_type", ""), "기타")
        kinds[k] = kinds.get(k, 0) + 1
    plex = len(plex_sessions) if plex_sessions is not None else None
    from . import plex_api
    struggle = sum(1 for x in plex_sessions or [] if plex_api.struggling(x))
    total = None if plex is None and ym is None else (plex or 0) + ym_streams(ym)
    return {"plex": plex, "plex_kinds": kinds, "ym": ym, "total": total, "struggle": struggle}


def watching_text(now: datetime | None = None, w: dict | None = None) -> str:
    now = now or now_kst()
    w = w if w is not None else watching()
    lines = [f"📺 **지금 시청 현황** ({now:%H:%M})"]
    ym_set = bool(YMPLAYER_URL and YMPLAYER_TOKEN)
    if w["total"] is None:
        lines.append("• 재생 정보를 못 받았어요 - 지금 몇 개가 재생 중인지 알 수 없음 (PLEX_TOKEN / PORING_YMPLAYER_URL·_TOKEN 확인)")
        return "\n".join(lines)
    if w["ym"] is None:   # 텔레그램/IPTV를 모르면 '아무도 안 봄'이라고 단정하면 안 된다
        lines.append(f"• Plex로 확인된 재생 **{w['plex'] or 0}**개 - YM_PLAYER(텔레그램/IPTV) 재생은 "
                     + ("연결이 안 돼서 모름 (주소/토큰 확인)" if ym_set else "봇에 연결 설정이 없어서 모름 (.env PORING_YMPLAYER_URL/_TOKEN)")
                     + ", 그쪽에서 보는 사람이 있을 수 있음")
    else:
        lines.append(f"• 모두 **{w['total']}**개 재생 중")
    if w["plex"] is None:
        lines.append("• Plex: 못 받음")
    else:
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(w["plex_kinds"].items(), key=lambda x: -x[1]))
        lines.append(f"• Plex: {w['plex']}" + (f" ({kinds})" if kinds else "")
                     + (f" - 그중 YM_PLAYER로 {w['ym']['plex']}" if w["ym"] and w["ym"].get("plex") else "")
                     + (f" · ⚠️ 버벅이는 재생 {w['struggle']}" if w.get("struggle") else (" · 모두 잘 나옴" if w["plex"] else "")))
    if w["ym"] is not None:
        bad = w["ym"].get("stalls", 0) + w["ym"].get("retries", 0)
        lines.append(f"• YM_PLAYER: 텔레그램 {w['ym']['telegram']} · IPTV/라디오 중계 {w['ym']['live']}"
                     + (f" · 팟캐스트 {w['ym']['podcast']}" if w["ym"].get("podcast") else "")
                     + (f" · ⚠️ 최근 5분 끊김 {w['ym'].get('stalls', 0)} / 재연결 {w['ym'].get('retries', 0)}" if bad else ""))
    try:
        from . import bookoasis
        rd = bookoasis.active_readers()
    except Exception:  # noqa: BLE001
        rd = None
    if rd is not None:
        kinds = rd.get("by_kind") or {}
        lines.append(f"• 북오아시스: 지금 쓰는 사람 {rd['active']}명 (책·웹툰 {kinds.get('book', 0)} · TTS {kinds.get('tts', 0)}"
                     f" · 오디오북 {kinds.get('audiobook', 0)} · 영상 {kinds.get('video', 0)}, 최근 {bookoasis.READERS_WINDOW_MIN}분)")
    else:
        lines.append("• 북오아시스: 지금 읽는 사람 수 모름 (BookOasis MCP에 get_active_users가 없거나 연결 안 됨)")
    st, load = stage(now), max_cpu(now)
    lines.append(f"-# 서버 경보 {st}단계" + (f" (지금 부하 지수 {load:g}%)" if load is not None else "")
                 + f" · 단계 기준값({'재생 중' if w['total'] else '재생 없음'}): 1~5단계 = "
                 + "/".join(f"{t:g}" for t in levels(bool(w["total"]))) + "% 이상 · 원본 주소로 바로 트는 IPTV는 안 보임")
    return "\n".join(lines)


_KINDS: dict | None = None   # 마지막 _viewing()이 본 종류별 재생 수 {"plex", "ymp", "live", "book"} (모르면 None)


def _viewing() -> tuple[int | None, int | None]:
    """(지금 재생 중인 수, 그중 버벅이는 수). 재생 = Plex 세션(Plex 앱 + YM_PLAYER의 Plex 재생) + YM_PLAYER 텔레그램/IPTV·라디오
    + 북오아시스를 쓰는 사람(책·웹툰 읽기, TTS, 오디오북, 영상 - bookoasis MCP get_active_users).
    버벅임 = Plex(버퍼링 중이거나 변환 속도 < 1.0) + YM_PLAYER가 알린 최근 5분 끊김/재연결 횟수 - 모르면 None."""
    plex = struggle = None
    try:
        from . import plex_api
        if plex_api.enabled():
            got = plex_api.sessions()
            if got is not None:
                plex, struggle = len(got), sum(1 for x in got if plex_api.struggling(x))
        if plex is None:
            from . import metrics
            plex = metrics.streams()
    except Exception:  # noqa: BLE001
        plex = None
    act = ymplayer_activity()
    ym = None if act is None else ym_streams(act)
    if act is not None and (act.get("stalls") or act.get("retries")):   # YM_PLAYER 재생기가 알린 끊김/재연결 (최근 5분)
        struggle = (struggle or 0) + act.get("stalls", 0) + act.get("retries", 0)
    books = _readers()   # 북오아시스에서 책·웹툰·오디오북·영상을 보는 사람 (사용자 개입으로 친다)
    global _KINDS
    _KINDS = None if plex is None and ym is None and books is None else {
        "plex": plex, "ymp": ym, "live": None if act is None else int(act.get("live", 0) or 0), "book": books}
    if plex is None and ym is None and books is None:
        return None, struggle
    return (plex or 0) + (ym or 0) + (books or 0), struggle


def _readers() -> int | None:
    """북오아시스를 지금 쓰는 사람 수 (bookoasis MCP get_active_users, 2분마다 묻고 기억). 모르면 None"""
    try:
        from . import bookoasis
        got = bookoasis.active_readers()
    except Exception:  # noqa: BLE001
        return None
    return None if got is None else int(got.get("active") or 0)


def _playing() -> int | None:
    return _viewing()[0]


def measure() -> dict:
    """[스레드에서] {서버: {"probe": dict|None, "running": {이름: CPU %}|None}, "_zeeps": dict|None, "_playing": int|None,
    "_struggle": 버벅이는 재생 수|None}."""
    out = {}
    for host in HOSTS:
        probe = parse_probe(_sh(host, _PROBE + svc_probe(HOSTS[host].get("svc") or [], HOSTS[host].get("svc_docker") or [])) or "")
        stats = _run(host, ["docker", "stats", "--no-stream", "--format", "'{{.Name}}\t{{.CPUPerc}}'"]
                     if HOSTS[host]["ssh"] else ["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}"])
        ps = _sh(host, "ps -eo pcpu=,args= --sort=-pcpu 2>/dev/null | head -25")   # 원인 가리기용 (loadcause)
        out[host] = {"probe": probe, "running": parse_stats(stats) if stats is not None else None,
                     "procs": loadcause.parse_ps(ps) if ps else None}
    # 호스트는 village-ctl.sh(강제 명령) 뒤에 있다 - 셸 대신 "probe"만 보낸다
    out["_zeeps"] = parse_probe(_run("zeeps", ["probe"]) or "") if ZEEPS_SSH else None
    # 호스트 전체에서 CPU를 쓰는 곳 (게스트별·프로세스별) - 부하 원인은 호스트 기준으로 가린다
    out["_host_top"] = loadcause.parse_host_top(_run("zeeps", ["top"]) or "") if ZEEPS_SSH else None
    out["_playing"], out["_struggle"] = _viewing()
    out["_kinds"] = dict(_KINDS) if _KINDS else None
    return out


# ===================================================================== 단계 판단 (순수)
def psi_alarm(psi: dict | None) -> bool:
    psi = psi or {}
    return (psi.get("cpu") or 0) > 10 or (psi.get("io") or 0) > 10 or (psi.get("memory") or 0) > 1


def idle_index(probe: dict | None) -> float | None:
    """아무도 안 볼 때(재생 0)의 지수 = max(메모리, I/O 압박) - CPU는 뺀다.
    보는 사람이 없으면 CPU를 100% 써서라도 책 입고·영상 인코딩을 빨리 끝내는 게 목표라 CPU는 경보 거리가 아니다.
    메모리가 차거나 디스크가 막히는 것은 그래도 위험하니 그대로 본다."""
    if not probe:
        return None
    vals = [v for v in (mem_index(probe, STAGES), (probe.get("psi") or {}).get("io")) if v is not None]
    return round(max(vals), 1) if vals else 0.0


def mem_alarm(psi: dict | None) -> bool:
    return ((psi or {}).get("memory") or 0) > 1


def psi_alarm_idle(psi: dict | None) -> bool:
    """재생 없을 때의 지연 경보 - CPU 압박(PSI cpu)은 빼고 I/O·메모리만"""
    psi = psi or {}
    return (psi.get("io") or 0) > 10 or (psi.get("memory") or 0) > 1


def levels(playing: bool) -> list[float]:
    return STAGES_PLAY if playing else STAGES


def stage_of(value: float, playing: bool) -> int:
    return sum(1 for t in levels(playing) if value >= t)


def next_stage(samples: list, current: int, changed_at: str, playing: bool, now: datetime) -> tuple[int, str]:
    """최근 기록으로 다음 단계와 이유. samples = [[시각, 지수, psi경보(bool)]]. 순수 함수 (테스트용)."""
    # 재생 중엔 1분 값으로 바로 판단하고 1분마다 올린다 (영상 재생으로 부하가 오르면 5분 기다리지 않게) - 내릴 때는 그대로 10분 평균
    win, up_every = (AVG_MIN_PLAY, UP_EVERY_MIN_PLAY) if playing else (AVG_MIN, UP_EVERY_MIN)
    since = (now - timedelta(minutes=win)).isoformat()
    recent = [s for s in samples if (s[0] > since if playing else s[0] >= since)]   # 재생 중: 마지막 1분(이번 측정)만
    if len(recent) < (1 if playing else 3):
        return current, ""
    avg = sum(s[1] for s in recent) / len(recent)
    alarm = bool(recent[-1][2]) if len(recent[-1]) > 2 else False
    target = min(TOP, stage_of(avg, playing) + (1 if alarm else 0))
    lv = levels(playing)
    tag = f"{win}분 평균 {avg:.0f}%" + (" · 재생 중 기준" if playing else "") + (" · 지연(PSI) 감지" if alarm else "")
    waited = not changed_at or changed_at <= (now - timedelta(minutes=up_every)).isoformat()
    if target > current:
        if avg >= lv[-1]:
            return TOP, tag + f" - 급등이라 바로 {TOP}단계"
        return (current + 1, tag) if waited else (current, "")
    if target < current and current > 0:
        floor = lv[current - 1] - DOWN_GAP
        since10 = (now - timedelta(minutes=DOWN_MIN)).isoformat()
        window = [s for s in samples if s[0] >= since10]
        covered = any(s[0] <= (now - timedelta(minutes=DOWN_MIN - 1)).isoformat() for s in samples)
        # PSI 경보는 "한 단계 더"일 뿐이다 - 경보가 계속 있어도(예: 다른 작업이 CPU를 붙잡고 있음) 지수+1이 지금보다 낮으면 내려간다
        # (예전엔 경보가 한 번이라도 있으면 못 내려가서, 4단계에 갇힌 채 짐꾼이 계속 묶여 있었다)
        # 내릴 때도 10분 평균으로 본다 (한 번 튄 값 때문에 몇 시간씩 못 내려오지 않게). 경보는 절반 넘게 울렸을 때만 +1.
        avg10 = sum(s[1] for s in window) / len(window) if window else 999.0
        alarmed = sum(1 for s in window if len(s) > 2 and s[2]) * 2 > len(window)
        calm = covered and len(window) >= DOWN_MIN * 0.6 and avg10 < floor and \
            stage_of(avg10, playing) + (1 if alarmed else 0) < current
        long_enough = not changed_at or changed_at <= since10
        if calm and long_enough:
            return current - 1, f"{DOWN_MIN}분 평균 {avg10:.0f}% (기준 {floor:g}% 아래)"
    return current, ""


COUNCIL = os.getenv("PORING_LOADSHED_COUNCIL", "1") not in ("0", "false", "False", "")   # 부하 대책 회의 (담당 보고 -> 애순이 지시)
COUNCIL_STAGE = int(os.getenv("PORING_LOADSHED_COUNCIL_STAGE", "2"))    # 이 단계 이상으로 오를 때 회의
COUNCIL_GAP_MIN = 30            # 회의는 이만큼에 한 번
DIRECTIVE_HOLD_MIN = 60         # 지시가 살아 있는 시간
DIRECTIVE_PATH = os.path.join(STATE_DIR, "loadshed_directive.json")
CAUSE_KIND = {"webtoon": "unit", "download": "rclone"}   # 원인 -> 늦출 수 있는 것 (짐꾼 / 업로드)
CAUSE_ACT = os.getenv("PORING_LOADSHED_CAUSE_ACT", "1") not in ("0", "false", "False", "")   # 원인에 맞춰 한 단계 일찍 늦추기


def plan(host: str, stage: int, st: dict, running: dict | None, now: datetime, playing: bool = True,
         struggling: bool = True, cause: str = "", order: dict | None = None) -> list[dict]:
    """지금 단계에 맞춰 할 일 [{"host", "do": stop|start|throttle|unthrottle, "name", "kind"?, "weight"?, "why"}].
    복구는 조치의 역순(마지막에 한 것부터). ttl이 지나면 단계와 상관없이 되돌린다. 순수 함수 (테스트용).
    짐꾼(units)/업로드(rclone) 늦추기는 재생 중이고 그 재생이 버벅일 때만 (struggling - 버퍼링/변환이 실시간을 못 따라감,
    STRUGGLE_HOLD_MIN분 유지). 아무도 안 보거나 잘 나오면 자료 등록을 그대로 둔다.
    원인(cause, loadcause)이 뚜렷하면 그 원인을 만든 쪽을 한 단계 일찍, 버벅임을 기다리지 않고 늦춘다 (재생 중일 때만):
    webtoon = 짐꾼(units), download = 업로드(rclone). 재생이 원인이면 재생은 건드리지 않고 지금처럼 다른 일을 미룬다."""
    need = playing and struggling
    early = {"unit": CAUSE_ACT and playing and cause == "webtoon", "rclone": CAUSE_ACT and playing and cause == "download"}
    # 대표(애순이)의 지시 (order = {"cause", "slow": True/False, "by"}): 늦추라고 한 원인은 버벅임을 기다리지 않고,
    # 재생이 없어도 SLOW_STAGE부터 늦춘다. 지켜보라고 한 원인은 미리 늦추지 않는다 (버벅이면 늦추는 건 그대로).
    order = order or {}
    okind = CAUSE_KIND.get(order.get("cause", ""))
    forced = {okind: True} if okind and order.get("slow") is True else {}
    if okind and order.get("slow") is False:
        early[okind] = False
    elif okind and forced:
        early[okind] = bool(playing)
    by = f" · {order.get('by') or '대표'} 지시" if forced else ""

    def slow_from(kind: str) -> int:
        return SLOW_STAGE - 1 if early.get(kind) else SLOW_STAGE

    def wanted(kind: str) -> bool:
        return need or bool(early.get(kind)) or bool(forced.get(kind))
    cfg = HOSTS[host]
    shed = st.get("shed") or {}
    slow = st.get("throttled") or {}
    restored = st.get("restored") or {}
    cool = (now - timedelta(minutes=COOLDOWN_MIN)).isoformat()
    stop_old = (now - timedelta(hours=STOP_TTL_H)).isoformat()
    slow_old = (now - timedelta(hours=SLOW_TTL_H)).isoformat()
    undo = []
    for n, t in shed.items():
        stale = n not in cfg["stop"] or protected(n)        # 예전 설정으로 내린 것 / 이제 보호 대상 -> 바로 되돌림
        if stale or stage < STOP_STAGE or t <= stop_old:
            undo.append((t, {"host": host, "do": "start", "name": n,
                             "why": "이제 조치 대상이 아님" if stale else
                             f"서버 경보 {stage}단계로 내려감" if stage < STOP_STAGE else f"{STOP_TTL_H:g}시간 지남(ttl)"}))
    for key, t in slow.items():
        stale = t["kind"] not in ("unit", "rclone") or protected(t["name"]) or \
            (t["kind"] == "unit" and t["name"] not in cfg["units"])
        kd = t.get("kind", "")
        if stale or stage < slow_from(kd) or not wanted(kd) or t.get("at", "") <= slow_old:
            undo.append((t.get("at", ""), {"host": host, "do": "unthrottle", "name": t["name"], "kind": t["kind"],
                                            "orig": t.get("orig"),
                                            "why": "시청 경로/이제 조치 대상이 아님" if stale else
                                            "재생이 없어 자료 등록 우선" if not playing and stage >= slow_from(kd) else
                                            "재생이 잘 나와서(버퍼링 없음) 자료 등록 우선" if not wanted(kd) and stage >= slow_from(kd) else
                                            f"서버 경보 {stage}단계로 내려감" if stage < slow_from(kd) else f"{SLOW_TTL_H:g}시간 지남(ttl)"}))
    acts = [a for _, a in sorted(undo, key=lambda x: x[0], reverse=True)]
    undone = {a["name"] for a in acts}
    if running is None:
        return acts
    why = f"서버 경보 {stage}단계"
    if stage >= STOP_STAGE:
        for name in cfg["stop"]:
            if protected(name) or name in shed or name not in running or restored.get(name, "") >= cool:
                continue
            if running[name] < IDLE_CPU:
                acts.append({"host": host, "do": "stop", "name": name, "why": f"{why}, 이 시설은 놀고 있음({running[name]:g}%)"})
    if stage >= slow_from("unit") and wanted("unit"):
        for name in cfg["units"]:
            key = f"unit:{name}"
            w = UNIT_WEIGHT.get(stage, max(UNIT_WEIGHT.values()) if stage < SLOW_STAGE else min(UNIT_WEIGHT.values()))
            if protected(name) or name in undone or restored.get(key, "") >= cool:
                continue
            if (slow.get(key) or {}).get("weight") != w:
                acts.append({"host": host, "do": "throttle", "name": name, "kind": "unit", "weight": w,
                             "why": f"{why} · " + ("원인이 웹툰 내려받기 - 서버를 위해 늦춤" + by if forced.get("unit") and not need and not early["unit"] else
                                                   "원인이 웹툰 내려받기 - 재생을 위해 미리 늦춤" + by if early["unit"] and not need else "재생이 버벅임")
                                    + " - 끄지 않고 늦춤(진행 중인 회차는 끝까지)"})
    if stage >= slow_from("rclone") and wanted("rclone"):
        if cfg.get("rclone"):
            key = "rclone:upload"
            if key not in slow and "upload" not in undone and restored.get(key, "") < cool:
                acts.append({"host": host, "do": "throttle", "name": "upload", "kind": "rclone", "weight": RCLONE_RATE,
                             "why": f"{why}" + (" · 원인이 영상 입고(올리기)" + by if (early["rclone"] or forced.get("rclone")) and not need else "")
                                    + f" - 업로드만 {RCLONE_RATE} (재생 읽기는 그대로)"})
    return acts


def _docker(host: str, do: str, name: str) -> bool:
    if protected(name):
        return False
    if DRY_RUN:
        print(f"[서버 조절] (시험) {host} docker {do} {name}")
        return True
    return _run(host, ["docker", do, name]) is not None


RCLONE_RC_USER = os.getenv("PORING_LOADSHED_RCLONE_RC_USER", "").strip()
RCLONE_RC_PASS = os.getenv("PORING_LOADSHED_RCLONE_RC_PASS", "")


def rclone_auth() -> tuple[str, str] | None:
    """rclone rc 로그인 (--rc-user/--rc-pass로 띄웠을 때). 둘 다 있어야 보낸다"""
    return (RCLONE_RC_USER, RCLONE_RC_PASS) if RCLONE_RC_USER and RCLONE_RC_PASS else None


def rclone_rc(url: str, method: str, body: dict, timeout: int = 8):
    """rclone rc 호출 (로그인이 설정돼 있으면 같이) -> requests 응답"""
    import requests
    return requests.post(f"{url}/{method}", json=body, auth=rclone_auth(), timeout=timeout)


def _rclone(host: str, rate: str) -> bool:
    import requests
    url = HOSTS[host].get("rclone")
    if not url:
        return False
    if DRY_RUN:
        print(f"[서버 조절] (시험) rclone bwlimit {rate}")
        return True
    try:
        r = rclone_rc(url, "core/bwlimit", {"rate": rate})
        if r.status_code in (401, 403):
            print("[서버 조절] rclone rc가 로그인을 요구합니다 - PORING_LOADSHED_RCLONE_RC_USER/_PASS를 확인하세요")
        return r.status_code == 200
    except requests.RequestException as e:
        print(f"[서버 조절] rclone bwlimit 실패: {e!r}"[:200])
        return False


def _throttle(host: str, a: dict) -> dict | None:
    """늦추기/되돌리기 실행. 반환: 성공하면 {"orig": 원래 값} (되돌리기는 {}), 아니면 None."""
    name, kind = a["name"], a["kind"]
    if a["do"] == "throttle" and (kind not in ("unit", "rclone") or protected(name)):
        return None
    if DRY_RUN:
        print(f"[서버 조절] (시험) {host} {a['do']} {kind} {name} {a.get('weight', '')}")
        return {"orig": None}
    q = shlex.quote(name)
    if kind == "rclone":
        return ({"orig": "off"} if _rclone(host, str(a["weight"])) else None) if a["do"] == "throttle" else \
            ({} if _rclone(host, "off") else None)
    if a["do"] == "throttle":
        orig = a.get("orig_known")
        if orig is None:
            o = (_sh(host, f"systemctl show -p CPUWeight --value {q}") or "").strip()
            orig = int(o) if o.isdigit() else None
        if _sh(host, f"systemctl set-property --runtime {q} CPUWeight={int(a['weight'])}") is None:
            return None
        return {"orig": orig}
    if kind == "cpus":      # 예전 버전이 건 컨테이너 CPU 상한 되돌리기 (이제는 걸지 않는다)
        cpus = (a.get("orig") or 0) / 1e9
        return {} if _run(host, ["docker", "update", "--cpus", f"{cpus:g}", name]) is not None else None
    if kind == "nice":      # 예전 버전이 낮춘 프로세스 우선순위 되돌리기
        pat = shlex.quote(f"[{name[0]}]{name[1:]}")
        _sh(host, f"p=$(pgrep -f {pat}); [ -n \"$p\" ] && renice -n 0 -p $p >/dev/null; true")
        return {}
    w = a.get("orig") or 100
    return {} if _sh(host, f"systemctl set-property --runtime {q} CPUWeight={w}") is not None else None


CLAM_LABEL = "보안 점검(ClamAV 바이러스 검사)"


def parse_ctl(out: str, stage: int, host: str = "zeeps") -> list[dict]:
    """village-ctl.sh "stage N"(또는 scan_script) 출력 -> 한 일 [{"host": host, ...}] (바뀐 것만 나온다)."""
    done, quota = [], ""
    for line in (out or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "stopped":
            done.append({"host": host, "do": "stop", "name": parts[1],
                         "why": f"서버 경보 {stage}단계 - 정기 스캔은 다음 타이머 때 다시 (실시간 감시는 유지)"})
        elif len(parts) >= 3 and parts[0] == "quota":
            quota = parts[2]
        elif len(parts) >= 2 and parts[0] == "mover":   # village-mover(스테이징 -> 드라이브 업로드) 속도
            sched = parts[1] == "schedule"
            done.append({"host": host, "do": "unthrottle" if sched else "throttle", "name": "village-mover", "kind": "mover",
                         "why": f"서버 경보 {stage}단계 - 드라이브 업로드 " + ("원래 시간표대로" if sched else f"{parts[1]}/s로")})
    if quota:
        slow = quota != "60%"
        done.append({"host": host, "do": "throttle" if slow else "unthrottle", "name": "clamav", "kind": "quota",
                     "why": f"서버 경보 {stage}단계 - 바이러스 검사 CPU {quota}로"})
    return done


def _write_stage(stage: int) -> list[dict]:
    """[매분] 가이드 6.3 게이트 + 바이러스 검사 조절: 호스트 village-ctl.sh에 "stage N" (호스트 타이머가 ExecCondition으로 읽는다).
    반환: 호스트에서 실제로 바뀐 것 (바이러스 검사 CPU 제한/정기 스캔 중단)."""
    if not STAGE_SSH or DRY_RUN:
        return []
    try:
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", STAGE_SSH, f"stage {int(stage)}"],
                           capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"[서버 조절] 호스트 단계 전달 실패: {e!r}"[:200])
        return []
    if p.returncode != 0:
        print(f"[서버 조절] 호스트 단계 전달 실패({p.returncode}): {p.stderr.strip()[:120]}")
        return []
    return parse_ctl(p.stdout, stage)


SCAN_QUOTA = {"hi": ("25%", 5), "lo": ("60%", 100)}   # (CPUQuota, CPUWeight) - 호스트 village-ctl과 같은 값


def scan_script(units: list[str], stage: int, prev: str | None) -> tuple[str, str]:
    """CT 안의 바이러스 검사 조절 셸 (호스트 village-ctl과 같은 규칙): 1단계~ CPU 25%·CPUWeight 5, 0단계면 60%·100,
    2단계~ 돌고 있는 정기 스캔 중단 (타이머는 그대로 - 다음 때 다시). 제한 값은 바뀔 때만 다시 건다.
    반환: (셸, 이번 단계의 제한 칸). 할 일이 없으면 셸은 ""."""
    safe = [u for u in units if re.fullmatch(r"[A-Za-z0-9_.@-]+", u)]
    level = "hi" if stage >= 1 else "lo"
    parts = []
    if safe and prev != level:
        q, w = SCAN_QUOTA[level]
        parts += [f"systemctl set-property --runtime {u} CPUQuota={q} CPUWeight={w} && echo quota {u} {q}" for u in safe]
    if stage >= 2:
        parts += [f"systemctl is-active -q {u} && systemctl stop {u} && echo stopped {u}" for u in safe]
    return ("; ".join(parts) + "; true") if parts else "", level


def _scan_gate(host: str, stage: int, st: dict) -> list[dict]:
    """[매분] 그 서버(CT) 안의 바이러스 검사를 단계에 맞춰 조절. 반환: 실제로 바뀐 것."""
    script, level = scan_script(HOSTS[host].get("scan") or [], stage, st.get("scan_level"))
    if not script:
        return []
    if DRY_RUN:
        print(f"[서버 조절] (시험) {host} 바이러스 검사 {level} {stage}단계")
        return []
    out = _sh(host, script)
    if out is None:
        return []
    st["scan_level"] = level
    return parse_ctl(out, stage, host)


def step(now: datetime | None = None, measurer=None, docker=None, throttler=None, stage_writer=None,
         scan_gate=None) -> list[dict]:
    """[매분, 스레드에서] 재고 -> 단계 -> 실제로 내리고/올리고/늦추고/되돌린다. 반환: 실제로 한 일 (단계 변화 포함)."""
    if not ENABLED:
        return []
    now = now or now_kst()
    readings = (measurer or measure)()
    docker = docker or _docker
    throttler = throttler or _throttle
    data = _load()
    hosts = data.setdefault("hosts", {})
    stamp0 = now.isoformat(timespec="seconds")
    since_raw = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
    zeeps = smooth(readings.get("_zeeps") or None, data.setdefault("zeeps", {}), stamp0, since_raw)
    playing = readings.get("_playing")
    idle = playing == 0   # 재생이 없다고 확인됨 (모르면 None - 그땐 예전처럼 CPU도 본다)
    # 재생 쪽 서비스(Plex·YMP)의 CPU 압박 - 읽혔으면 재생 중 CPU는 이것으로 (모든 서버에 같이 - 같은 호스트 위)
    svc = {}
    for h in HOSTS:
        svc.update(((readings.get(h) or {}).get("probe") or {}).get("svc") or {})
    svc.update((readings.get("_zeeps") or {}).get("svc") or {})   # 호스트의 rclone 마운트 (village-ctl probe)
    # 보고 있는 종류가 쓰는 것만 지수에 (아무것도 안 걸리면 0 - 지금 보는 것은 기다리지 않음)
    used = svc_watched(svc, readings.get("_kinds"))
    svc_idx = svc_index(used) if used else (0.0 if svc else None)
    if readings.get("_struggle"):
        data["struggle_at"] = stamp0
    struggling = bool(playing) and data.get("struggle_at", "") >= (now - timedelta(minutes=STRUGGLE_HOLD_MIN)).isoformat()
    done = []
    stamp = now.isoformat(timespec="seconds")
    # 부하 원인은 호스트 전체 기준 (호스트에 붙을 수 있을 때): 모든 게스트·호스트 자체의 프로세스로 한 번 가려 모든 서버에 쓴다
    host_top = readings.get("_host_top")
    host_cause = None
    if host_top:
        rows = loadcause.host_procs(host_top, {h: (readings.get(h) or {}).get("procs") for h in HOSTS})
        host_cause = dict(loadcause.classify(rows, None, playing, struggling), at=stamp, guests=loadcause.guests_line(host_top))
        data["host"] = {"cause": host_cause, "guests": [list(g) for g in host_top["guests"][:8]], "cores": host_top.get("cores"), "at": stamp}
    for host in HOSTS:
        r = readings.get(host) or {}
        st = hosts.setdefault(host, {})
        probe = smooth(r.get("probe"), st, stamp, since_raw)
        if probe is None and r.get("cpu") is not None:      # 예전 모양 (cpu만) - 지수로 그대로 쓴다
            probe = {"index": r["cpu"], "cpu": r["cpu"], "psi": {}}
        if probe is not None:
            if idle:   # 아무도 안 봄: CPU는 일(입고·인코딩)에 다 써도 된다 - 메모리·I/O만 본다
                index = max(idle_index(probe) or 0, idle_index(zeeps) or 0)
                alarm = psi_alarm_idle(probe.get("psi")) or psi_alarm_idle((zeeps or {}).get("psi"))
            elif svc_idx is not None:   # 재생 중(또는 모름): 재생 서비스가 CPU를 기다리는 정도 + 메모리·I/O (서버 전체 CPU %는 안 봄)
                # 재생 중 I/O는 서버 전체가 아니라 재생 서비스의 io.pressure로 본다 (svc에 들어 있음). 메모리는 85%부터
                index = max(svc_idx, mem_index(probe, STAGES_PLAY) or 0, mem_index(zeeps, STAGES_PLAY) or 0)
                alarm = svc_alarm(used) or mem_alarm(probe.get("psi")) or mem_alarm((zeeps or {}).get("psi"))
            else:
                index = max(probe["index"], (zeeps or {}).get("index") or 0)
                alarm = psi_alarm(probe.get("psi")) or psi_alarm((zeeps or {}).get("psi"))
            # 예전 버전 기록([시각, 전체 CPU(nice 포함)])은 지수가 아니라서 버린다 - 안 버리면 배포 직후 옛 값으로 단계가 튄다
            kept = [x for x in (st.get("samples") or []) if len(x) >= 3]
            st["samples"] = kept[-(KEEP_SAMPLES - 1):] + [[stamp, index, alarm]]
            st["last_cpu"], st["at"] = index, stamp
            st["detail"] = {k: probe.get(k) for k in ("cpu", "busy", "mem")} | {"psi": probe.get("psi") or {}, "idle": idle,
                                                                                "svc": svc, "svc_index": svc_idx,
                                                                                "svc_used": sorted(used), "kinds": readings.get("_kinds")}
        if r.get("running") is not None:   # 매분 도는 컨테이너 목록 - facilities.quick이 사람이 끄고 켠 것도 바로 잡는다
            st["running"], st["running_at"] = sorted(r["running"]), stamp
        st["playing"] = playing
        if host_cause is not None:        # 왜 바쁜지 (웹툰 내려받기 / 영상 입고 / 재생 / 보안 점검) - 호스트 전체 기준
            st["cause"] = dict(host_cause)
        elif r.get("procs") is not None or r.get("running") is not None:   # 호스트에 못 붙으면 그 서버 안에서만
            st["cause"] = dict(loadcause.classify(r.get("procs"), r.get("running"), playing, struggling), at=stamp)
        if probe is None:          # 못 쟀으면 단계는 그대로, 아무것도 안 한다
            continue
        cur = int(st.get("stage", 0))
        cause = (st.get("cause") or {}) if (st.get("cause") or {}).get("at") == stamp else {}
        new, why = next_stage(st.get("samples") or [], cur, st.get("stage_at", ""), bool(playing), now)
        if new != cur:
            st["stage"], st["stage_at"] = new, stamp
            done.append({"host": host, "do": "stage", "name": "서버 경보", "from": cur, "to": new, "why": why,
                         "cpu": st["last_cpu"], "alert": new >= TOP or st["last_cpu"] > ALERT,
                         "cause": cause.get("cause", ""), "cause_top": cause.get("top", ""), "guests": cause.get("guests", "")})
            print(f"[서버 조절] {host} 서버 경보 {cur} -> {new}단계 - {why}" + (f" · 원인 {cause['label']} {cause.get('top', '')}" if cause.get("cause") else ""))
        st["struggling"] = struggling
        # 조치에 쓰는 원인은 STRUGGLE_HOLD_MIN분 동안 붙들어 둔다 (분마다 원인이 오락가락해도 늦췄다 풀었다 하지 않게)
        held = st.setdefault("cause_at", {})
        if cause.get("cause") in ("webtoon", "download"):
            held[cause["cause"]] = stamp
        hold_since = (now - timedelta(minutes=STRUGGLE_HOLD_MIN)).isoformat(timespec="seconds")
        plan_cause = cause.get("cause", "") if cause.get("cause") in ("webtoon", "download") else \
            next((k for k in ("webtoon", "download") if held.get(k, "") >= hold_since), cause.get("cause", ""))
        for a in plan(host, new, st, r.get("running"), now, bool(playing), struggling, plan_cause, directive(host, now)):
            a.setdefault("cause", cause.get("cause", ""))
            if a["do"] in ("stop", "start"):
                if not docker(host, a["do"], a["name"]):
                    continue
                if a["do"] == "stop":
                    st.setdefault("shed", {})[a["name"]] = stamp
                else:
                    (st.get("shed") or {}).pop(a["name"], None)
                    st.setdefault("restored", {})[a["name"]] = stamp
            else:
                key = f"{a['kind']}:{a['name']}"
                prev = (st.get("throttled") or {}).get(key)
                if a["do"] == "throttle" and prev:
                    a["orig_known"] = prev.get("orig")
                got = throttler(host, a)
                a.pop("orig_known", None)
                if got is None:
                    continue
                if a["do"] == "throttle":
                    st.setdefault("throttled", {})[key] = {"kind": a["kind"], "name": a["name"], "weight": a.get("weight"),
                                                           "orig": prev.get("orig") if prev else got.get("orig"),
                                                           "at": prev.get("at", stamp) if prev else stamp}
                else:
                    (st.get("throttled") or {}).pop(key, None)
                    if "ttl" in a.get("why", ""):     # 쿨다운은 ttl로 푼 것만 (재생이 끝나 푼 건 다시 틀면 바로 양보해야)
                        st.setdefault("restored", {})[key] = stamp
            a["cpu"] = st.get("last_cpu")
            done.append(a)
            word = {"stop": "내림", "start": "다시 올림", "throttle": "늦춤", "unthrottle": "되돌림"}[a["do"]]
            print(f"[서버 조절] {host} {a['name']} {word} - {a['why']}")
    idx_now = [st["last_cpu"] for h, st in hosts.items() if h in HOSTS and st.get("at") == stamp and st.get("last_cpu") is not None]
    if idx_now:
        record_hour(data, now, max(idx_now), playing)
    top = max((int(st.get("stage", 0)) for h, st in hosts.items() if h in HOSTS), default=0)
    for a in (stage_writer or _write_stage)(top):
        a["cpu"] = (zeeps or {}).get("index")
        done.append(a)
        print(f"[서버 조절] zeeps {a['name']} {'늦춤' if a['do'] == 'throttle' else '되돌림' if a['do'] == 'unthrottle' else '중단'} - {a['why']}")
    # CT 안의 바이러스 검사 (호스트 것과 같은 규칙, 같은 단계 = 가장 높은 단계 - 호스트 위에서 같이 CPU를 나눠 쓰므로)
    for host in HOSTS:
        if not HOSTS[host].get("scan") or (hosts.get(host) or {}).get("at") != stamp:   # 못 쟀으면(못 붙으면) 안 건드림
            continue
        for a in (scan_gate or _scan_gate)(host, top, hosts[host]):
            a["cpu"] = hosts[host].get("last_cpu")
            done.append(a)
            print(f"[서버 조절] {host} {a['name']} {'늦춤' if a['do'] == 'throttle' else '되돌림' if a['do'] == 'unthrottle' else '중단'} - {a['why']}")
    if done:
        data["log"] = (data.get("log") or [])[-99:] + [{**a, "at": now.isoformat(timespec="minutes")} for a in done]
    _save(data)
    _notify_village(done)
    return done


# 마을(proxmox-village) 연출: 서버 조절이 실제 조치를 할 때마다, '비서'가 담당 캐릭터에게
# 가서 업무 지시를 하는 전달 연출을 마을에 남긴다(읽기 전용, 실패는 조용히 무시 - 실제 제어엔
# 영향 없음). 조치 이름 -> 마을 주민 이름 매핑은 선택(PORING_LOADSHED_VILLAGE_NAMES, JSON).
_VILLAGE_SECRETARY = os.getenv("PORING_LOADSHED_VILLAGE_SECRETARY", "비서").strip() or "비서"
try:
    _VILLAGE_NAME_MAP = json.loads(os.getenv("PORING_LOADSHED_VILLAGE_NAMES", "") or "{}")
    if not isinstance(_VILLAGE_NAME_MAP, dict):
        _VILLAGE_NAME_MAP = {}
except ValueError:
    _VILLAGE_NAME_MAP = {}
_VILLAGE_WORD = {"stop": "내림", "start": "다시 올림", "throttle": "늦춤", "unthrottle": "되돌림"}
_VILLAGE_ICON = {"stop": "⛔", "start": "✅", "throttle": "🐢", "unthrottle": "✅"}


def _notify_village(done: list) -> None:
    try:
        from core import village_bridge
    except Exception:
        return
    if not village_bridge.enabled():
        return
    for a in done or []:
        do = a.get("do")
        if do not in _VILLAGE_WORD:        # stage(경보 단계) 등 캐릭터별 지시가 아닌 것은 건너뜀
            continue
        name = str(a.get("name") or "").strip()
        if not name:
            continue
        target = str(_VILLAGE_NAME_MAP.get(name, name))
        village_bridge.post_event(
            _VILLAGE_SECRETARY, target, kind="업무지시",
            icon=_VILLAGE_ICON.get(do, "📋"),
            say=str(a.get("why") or "")[:60], reply=_VILLAGE_WORD[do])


# 부하 대책 회의(담당 보고 -> 대표 지시)에서 오간 '대화'를 마을의 '대화 창'에 그대로 보여 준다.
# 담당자 발언은 '담당 -> 대표' 대화로, 대표의 결론은 '대표 -> 담당들' 대화로 남긴다
# (kind="ask" 로 보내면 마을이 전용 대화 창에 쌓는다; 읽기 전용·연출 전용, 실패는 조용히 무시).
def _notify_village_council(res: dict | None) -> None:
    if not res:
        return
    try:
        from core import village_bridge
    except Exception:
        return
    if not village_bridge.enabled():
        return
    chair = (str(res.get("chair") or "").strip()) or "대표"
    for t in (res.get("lines") or []):
        name = str(t.get("speaker") or "").strip()
        line = str(t.get("line") or "").strip()
        if not name or not line:
            continue
        village_bridge.post_event(name, chair, kind="ask", icon="🗣️", say=line[:300])
    say = str(((res.get("decision") or {}).get("say")) or "").strip()
    if say:
        village_bridge.post_event(chair, "담당들", kind="ask", icon="🧑‍⚖️", say=say[:300])


# ===================================================================== 부하 대책 회의 (담당 보고 -> 대표 지시)
def _directives() -> dict:
    try:
        with open(DIRECTIVE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def directive(host: str, now: datetime | None = None) -> dict:
    """그 서버에 지금 살아 있는 대표 지시 {"cause", "slow", "by", "say", "at"} (없거나 지났으면 {})"""
    d = (_directives().get("hosts") or {}).get(host) or {}
    now = now or now_kst()
    if not d or d.get("at", "") < (now - timedelta(minutes=DIRECTIVE_HOLD_MIN)).isoformat():
        return {}
    return d


def _save_directives(data: dict) -> None:
    os.makedirs(os.path.dirname(DIRECTIVE_PATH), exist_ok=True)
    tmp = DIRECTIVE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DIRECTIVE_PATH)


def council_event(done: list[dict], now: datetime | None = None) -> dict | None:
    """방금 한 일 중 회의를 열 일: COUNCIL_STAGE 이상으로 오른 경보 (그 서버에서 COUNCIL_GAP_MIN에 한 번)"""
    if not COUNCIL:
        return None
    now = now or now_kst()
    held = _directives().get("held") or {}
    since = (now - timedelta(minutes=COUNCIL_GAP_MIN)).isoformat()
    ups = [a for a in done if a.get("do") == "stage" and a.get("to", 0) > a.get("from", 0) and a["to"] >= COUNCIL_STAGE
           and held.get(a["host"], "") < since]
    return max(ups, key=lambda a: a["to"]) if ups else None


COUNCIL_SPEC = """담당자들의 보고를 듣고 대표로서 지시한다. 고를 수 있는 것은 하나다: 부하의 원인을 만든 쪽(웹툰 내려받기면 원고 운반 봇,
영상 입고면 클라우드 업로드)을 지금 늦출지, 지켜볼지. 재생·책 열람은 어떤 경우에도 건드리지 않는다.
- 지금 보는 사람이 있고 원인이 뚜렷하면 늦춘다.
- 보는 사람이 없으면 CPU가 100%여도 늦추지 않는다 - 그 시간엔 입고·인코딩을 최대한 빨리 끝내는 게 목표다.
  보는 사람이 없을 때 늦추는 것은 메모리가 거의 찼거나 디스크 I/O가 막혀(I/O 압박) 서버가 위험할 때뿐이다.
- 원인이 재생 자체이거나, 원인을 모르거나, 곧 내려갈 것 같으면 지켜본다 (자료 등록을 괜히 막지 않는다).
JSON으로만: {"slow": true/false, "reason": "한 문장", "say": "내 말투로 지시하는 1~2문장 - 누구에게 무엇을 하라고"}"""


def hold_council(event: dict, now: datetime | None = None, council=None) -> dict | None:
    """[잠금 안에서, 매분 측정과 따로] 담당자들이 자기 시설 상황을 보고하고 대표가 지시한다. 지시를 저장하고 돌려준다."""
    from . import stewards
    now = now or now_kst()
    host = event["host"]
    data = _load()
    st = (data.get("hosts") or {}).get(host) or {}
    cause = (st.get("cause") or {}).get("cause") or event.get("cause") or "other"
    info = loadcause.CAUSES.get(cause) or loadcause.CAUSES["other"]
    hostinfo = data.get("host") or {}
    cores = hostinfo.get("cores") or 1
    guests = " · ".join(f"{g[0]} {g[2] / cores:.0f}%" for g in hostinfo.get("guests") or [] if g[2] / cores >= 3) or "모름"
    parties = list(dict.fromkeys(["loadshed"] + list(loadcause.stewards_of(cause)) + ["plex"]))[:5]
    facts = (f"서버 {host} 경보 {event.get('from')} → {event.get('to')}단계 ({event.get('why', '')}), 부하 지수 {event.get('cpu')}%\n"
             f"호스트 전체에서 CPU를 많이 쓰는 곳(머신 대비): {guests}\n"
             f"가려낸 원인: {info['label']}" + (f" ({(st.get('cause') or {}).get('top', '')})" if (st.get('cause') or {}).get('top') else "") + "\n"
             + "\n".join(f"- {stewards.SYSTEMS[k]['label']}: {stewards.status_line(k, data)}" for k in parties if k in stewards.SYSTEMS)
             + "\n\n[보고 요령] 내 시설이 지금 무슨 일을 얼마나 해내고 있는지(그 일이 부하의 원인인지) 위 숫자로 보고한다. "
               "목표는 일을 멈추지 않고 끝까지 해내는 것 - 원인이 내 쪽이어도 시청을 지키면서 일을 계속할 방법(순서 바꾸기·잠깐 나누기)을 "
               "먼저 내고, 정말 줄여야 하면 얼마만큼만인지 말한다.")
    try:
        res = (council or stewards.council)("서버 부하 대책 회의", facts, parties, COUNCIL_SPEC)
    except Exception as e:  # noqa: BLE001
        print(f"[서버 조절] 부하 대책 회의 실패: {e}")
        res = None
    _notify_village_council(res)   # 회의에서 오간 대화를 마을 '대화 창'에 보여 준다
    store = _directives()
    store.setdefault("held", {})[host] = now.isoformat(timespec="seconds")
    d = (res or {}).get("decision") or {}
    if not isinstance(d.get("slow"), bool):      # 결론을 못 냈으면 지시 없음 - 예전 자동 규칙대로
        _save_directives(store)
        return None
    order = {"cause": cause, "slow": d["slow"], "by": (res or {}).get("chair") or "대표", "at": now.isoformat(timespec="seconds"),
             "say": str(d.get("say") or "")[:300], "reason": str(d.get("reason") or "")[:200], "stage": event.get("to")}
    store.setdefault("hosts", {})[host] = order
    _save_directives(store)
    print(f"[서버 조절] {host} 대표 지시: {'늦춤' if order['slow'] else '지켜봄'} (원인 {info['label']}) - {order['reason']}")
    return order


# ===================================================================== 이야기 / 다른 모듈
LABELS = {"bookoasis_assistant.service": "편집국 원고 운반 자동화 봇", "upload": "클라우드로 가는 원고 업로드",
          "clamav": CLAM_LABEL, "clamav-risk-scan.service": "매시 바이러스 검사", "clamav-deep-scan.service": "새벽 정밀 바이러스 검사"}
STAGE_NAMES = {0: "평시", 1: "경계", 2: "방역 정지", 3: "방어", 4: "짐꾼 늦춤", 5: "짐꾼 최소"}


def _label(name: str) -> str:
    from .facilities import FACILITIES
    return LABELS.get(name) or (FACILITIES[name][0] if name in FACILITIES else name)


def stewards_chair() -> str:
    from . import stewards
    return stewards.CHAIR


def _story(a: dict) -> tuple[str, str, str]:
    """한 일 하나 -> (이야기 글, 사건 제목, 표시)."""
    from .josa import has_batchim, j
    if a["do"] == "stage":
        up = a["to"] > a["from"]
        name = STAGE_NAMES.get(a["to"], "")
        if up:
            extra = loadcause.story(a.get("cause", ""), a.get("cause_top", ""))   # 원인에 따라 할 일이 다르다
            text = (f"{j(ACTOR, '이')} 서버 경보를 {a['to']}단계({name})로 올렸다 ({a['why']})."
                    + (extra or " 영상과 책 열람은 그대로 지키고, 짐 나르는 일과 정비부터 쉬게 한다.")
                    + (f" (호스트에서 CPU를 많이 쓰는 곳: {a['guests']})" if a.get("guests") else ""))
        else:
            text = f"{j(ACTOR, '이')} 서버 경보를 {a['to']}단계({name})로 내렸다 ({a['why']}). 쉬던 일이 차례로 돌아온다."
        c = loadcause.CAUSES.get(a.get("cause", "")) if up else None
        tail = f" · {c['mark']} {c['label']}" if c and c["story"] else ""
        return (text, f"서버 경보 {a['to']}단계 ({name}){tail}",
                ("⚠️ " if a.get("alert") else "") + ("⬆" if up else "⬇") + f" {a['to']}단계{tail}")
    label = _label(a["name"])
    ro = label + ("으로" if has_batchim(label) and (ord(label[-1]) - 0xAC00) % 28 != 8 else "로")   # ㄹ 받침은 "로"
    return {
        "stop": (f"{j(ACTOR, '이')} 서버 부하를 줄이려고 {label}의 불을 잠시 껐다 ({a['why']}).",
                 f"{label} 잠시 소등 (서버 조절)", "⏸ 내림"),
        "start": (f"{j(ACTOR, '이')} {label}에 다시 불을 켰다 ({a['why']}).", f"{label} 다시 점등 (서버 조절)", "▶ 다시 올림"),
        "throttle": ((f"{stewards_chair()}의 지시로 " if "지시" in a.get("why", "") else "")
                     + f"{j(ACTOR, '이')} 서버 부하를 줄이려고 {ro} 가는 리소스 흐름을 좁혔다 ({a['why']}).",
                     f"{label} 리소스 흐름 제한 (서버 조절)", "🐢 늦춤"),
        "unthrottle": (f"{j(ACTOR, '이')} {ro} 가는 리소스 흐름을 원래대로 되돌렸다 ({a['why']}).",
                       f"{label} 리소스 흐름 복구 (서버 조절)", "↩ 되돌림"),
    }[a["do"]]


def merge_same(done: list[dict]) -> list[dict]:
    """같은 내용의 일을 하나로: 같은 Proxmox 호스트(zeeps) 위의 게스트들(etc·plex01)은 부하·원인이 같아서 경보 단계가
    똑같이 바뀌는 일이 많다 - 서버 이름만 다른 같은 말을 두 번 하지 않게 host를 'etc·plex01'로 묶는다 (순서 유지)."""
    out, seen = [], {}
    for a in done:
        key = repr(sorted((k, str(v)) for k, v in a.items() if k != "host"))
        if key in seen:
            hosts = seen[key]["host"].split("·")
            if a["host"] not in hosts:
                seen[key]["host"] = "·".join(hosts + [a["host"]])
            continue
        seen[key] = dict(a)
        out.append(seen[key])
    return out


def notify(done: list[dict], now: datetime | None = None, post=None) -> None:
    """[한 즉시, 잠금 없이] 채널에 바로 알린다 - 실제로 무엇을 했는지(서버/대상/동작/이유) + 이야기 한 줄."""
    from . import agents as ag
    now = now or now_kst()
    post = post or (lambda text: ag._post_as(NAME, text))
    for a in merge_same(done):
        text, _, mark = _story(a)
        warn = "\n⚠️ 부하 지수가 높아요 - 시청 경로는 건드리지 않았고, 계속 높으면 직접 확인이 필요해요." if a.get("alert") else ""
        post(f"-# {NAME} · {now:%H:%M} · {a['host']} `{a['name']}` {mark}\n{text}{warn}")


# 시설 -> 그 일을 바로 겪는 기관 (그 기관 사람 몇 명이 지금 반응한다)
OWNERS = {"bookoasis_assistant.service": "BOOK", "upload": "BOOK"}


def key_people(names: list[str], agents: list[dict] | None = None, per_company: int = 2, cause: str = "") -> list[str]:
    """바로 반응할 사람: 권지아(서버 담당) + 시설관리팀장 권태준 + 조치를 당한 시설의 담당자(stewards) + 시청 담당 소라
    (그 시설이 밀린 게 시청 때문이니 서로 아웅다웅) - 담당이 없는 시설이면 그 기관 사람 몇 명."""
    from . import stewards, worldcfg
    from .agents import load_agents
    from .facilities import FACILITIES
    agents = agents if agents is not None else load_agents()
    out = [ACTOR, "권태준"] + ([stewards.steward("chair", agents)] if "서버 경보" in names else [])   # 단계는 총괄도 바로 안다
    out += [stewards.steward(k, agents) for k in loadcause.stewards_of(cause)]   # 원인을 맡은 사람들 (웹툰=원고 운반·서가, 입고=배급·업로드, 재생=시청)
    for name in names:
        key = stewards.for_name(name)
        if key and key != "loadshed":
            out += [stewards.steward(key, agents), stewards.steward("plex", agents)]
            continue
        company = FACILITIES[name][1] if name in FACILITIES else getattr(worldcfg, OWNERS.get(name, ""), "")
        if company in worldcfg.OFFICES:
            out += [a["name"] for a in agents if a.get("company") == company][:per_company]
    return list(dict.fromkeys(out))


def reflect(done: list[dict], react=None) -> list[str]:
    """[잠금 안에서, notify 바로 뒤] 인물 세계에 바로 반영: 거리 사건 + 관련 인물이 지금 반응 + 권지아 기억."""
    from . import agents as ag, memory
    react = react or ag.react_now
    reacted = []
    for a in merge_same(done):
        text, title, _ = _story(a)
        try:
            reacted += react(text, title, key_people([a["name"]], cause=a.get("cause", "") if a.get("do") == "stage" and a.get("to", 0) > a.get("from", 0) else ""))
        except Exception as e:  # noqa: BLE001
            print(f"[서버 조절] 세계 반영 실패: {e}")
        memory.remember(ACTOR, text, 5, [], "서버")
    return reacted


def announce(done: list[dict], now: datetime | None = None, post=None, react=None) -> None:
    """notify + reflect (테스트/단독 실행용 - 봇은 둘을 나눠 부른다: 알림은 바로, 반영은 잠금 안에서)."""
    notify(done, now, post)
    reflect(done, react)


def quiet_names(now: datetime | None = None, minutes: int = 90) -> set[str]:
    """지금 이 기능이 꺼 둔 컨테이너 + 최근 다시 켠 컨테이너 (facilities가 사고로 치지 않게)."""
    now = now or now_kst()
    since = (now - timedelta(minutes=minutes)).isoformat()
    out = set()
    for st in (_load().get("hosts") or {}).values():
        out |= set(st.get("shed") or {})
        out |= {n for n, t in (st.get("restored") or {}).items() if t >= since}
    return out


HOURLY_KEEP_DAYS = 14


def record_hour(data: dict, now: datetime, index: float, playing: int | None) -> None:
    """시간대별 기록 (waitfree가 한가한 시간대를 고를 때 쓴다): data["hourly"]["YYYY-MM-DDTHH"] =
    [지수 합, 표본 수, 재생 여부를 안 표본 수, 그중 재생 중이던 표본 수] - 최근 HOURLY_KEEP_DAYS일만."""
    h = data.setdefault("hourly", {})
    s = h.setdefault(now.strftime("%Y-%m-%dT%H"), [0.0, 0, 0, 0])
    s[0], s[1] = round(s[0] + float(index), 1), s[1] + 1
    if playing is not None:
        s[2] += 1
        s[3] += 1 if playing else 0
    cutoff = (now - timedelta(days=HOURLY_KEEP_DAYS)).strftime("%Y-%m-%dT%H")
    for k in [k for k in h if k < cutoff]:
        del h[k]


def watchers(now: datetime | None = None, fresh_min: int = 15) -> int | None:
    """최근 측정 때 재생 중이던 수 (0이면 아무도 안 봄). 모르거나 오래됐으면 None - 그땐 '아무도 안 봄'으로 단정하지 않는다."""
    now = now or now_kst()
    since = (now - timedelta(minutes=fresh_min)).isoformat()
    vals = [st.get("playing") for st in (_load().get("hosts") or {}).values() if st.get("at", "") >= since]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def max_cpu(now: datetime | None = None, fresh_min: int = 15) -> float | None:
    """두 서버 중 높은 쪽의 최근 부하 지수 (raids 서버 부하용 - 아무도 안 볼 땐 CPU를 뺀 메모리·I/O). 오래됐으면 None."""
    now = now or now_kst()
    since = (now - timedelta(minutes=fresh_min)).isoformat()
    vals = [st["last_cpu"] for st in (_load().get("hosts") or {}).values()
            if st.get("last_cpu") is not None and st.get("at", "") >= since]
    return max(vals) if vals else None


def stage(now: datetime | None = None, fresh_min: int = 15) -> int:
    """지금 가장 높은 서버 경보 단계 (오래됐으면 0)."""
    now = now or now_kst()
    since = (now - timedelta(minutes=fresh_min)).isoformat()
    return max([int(st.get("stage", 0)) for st in (_load().get("hosts") or {}).values() if st.get("at", "") >= since] or [0])


def summary(now: datetime | None = None) -> str:
    now = now or now_kst()
    data = _load()
    lines = [f"💠 **서버 조절** (지수 = max(CPU nice 제외, 메모리, I/O 압박) - 재생 없을 땐 CPU는 빼고 메모리·I/O만, 5분 평균 재생 없음 {'/'.join(f'{t:g}' for t in STAGES)}% · "
             f"재생 중 {'/'.join(f'{t:g}' for t in STAGES_PLAY)}% = 1~{TOP}단계) - 시청 경로(북오아시스·Plex·Tautulli·YM_PLAYER·SHYNI·flaskfarm)는 절대 안 건드림"
             + (" (시험 모드)" if DRY_RUN else "")]
    word = {"stop": "내림", "start": "올림", "throttle": "늦춤", "unthrottle": "되돌림", "stage": "단계"}
    for host, cfg in HOSTS.items():
        st = (data.get("hosts") or {}).get(host) or {}
        idx, det = st.get("last_cpu"), st.get("detail") or {}
        parts = [f"{n}(1단계~ 정지)" for n in cfg["stop"]] + [f"{n}({SLOW_STAGE}단계~ 늦춤)" for n in cfg["units"]] \
            + ([f"rclone 업로드({SLOW_STAGE}단계~ 제한)"] if cfg.get("rclone") else [])
        lines.append(f"• {host}: {int(st.get('stage', 0))}단계({STAGE_NAMES.get(int(st.get('stage', 0)), '')}) · 지수 "
                     + (f"{idx:g}%" if idx is not None else "모름")
                     + (f" (CPU {det.get('busy')}% · 메모리 {det.get('mem')}% · I/O {(det.get('psi') or {}).get('io')})" if det else "")
                     + (" · 보는 사람 없음 - CPU는 입고·인코딩에 다 써도 정상" if det.get("idle") else "")
                     + (f" · 재생 {st['playing']}" + (" (버벅임 있음)" if st.get("struggling") else "") if st.get("playing") else "")
                     + (f" · 원인 {st['cause']['label']}" + (f"({st['cause']['top']})" if st['cause'].get('top') else "")
                        if (st.get("cause") or {}).get("cause") not in (None, "", "other") else "")
                     + f" · 대상 {', '.join(parts) or '없음'}"
                     + (f" · 지금 내려 둔 것 {', '.join(st['shed'])}" if st.get("shed") else "")
                     + (f" · 지금 늦춘 것 {', '.join(t['name'] for t in st['throttled'].values())}" if st.get("throttled") else ""))
    for g in (data.get("log") or [])[-5:][::-1]:
        what = f"{g.get('from')}→{g.get('to')}단계" if g.get("do") == "stage" else f"{g['name']} {word.get(g['do'], g['do'])}"
        lines.append(f"  - {g['at'][5:16].replace('T', ' ')} {g['host']} {what} ({g['why']})")
    return "\n".join(lines)


def running_by_server(now: datetime | None = None, fresh_sec: int = 150) -> dict[str, list[str]]:
    """방금 잰 도는 컨테이너 목록 {facilities 서버 키(docker MCP 이름): [이름]} (오래됐거나 못 쟀으면 빠진다)."""
    now = now or now_kst()
    since = (now - timedelta(seconds=fresh_sec)).isoformat(timespec="seconds")
    out = {}
    for host, st in (_load().get("hosts") or {}).items():
        if host in HOSTS and st.get("running_at", "") >= since and st.get("running") is not None:
            out[HOSTS[host]["docker_mcp"]] = list(st["running"])
    return out

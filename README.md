# discord_bot_v2 (아메하나)

기존 `yume-script/discord_bot`을 대체하는 새 디스코드 봇의 뼈대입니다.
기존 봇 운영 중 겪었던 문제(구조·보안·동시성·중복 구현)를 반영해 초기 구조를 잡았고,
카톡 연동은 실제 원본 코드(`app.py`, `app_config.py`, `app_kakao_handler.py`)를 확인해서
그대로 이식했습니다.

## 결정된 방향
- **페르소나**: 이 봇(디스코드/카톡)은 **"아메하나"**. 포링푸드(porning_food)는 별개 봇 인격
  **"애순이"**를 그대로 유지 — 두 프로젝트는 완전히 독립적이라 서로 페르소나가 섞이지 않는다
  (자세한 관계는 아래 TODO의 "포링푸드" 항목 참고).
- 카톡 로그 / 벡터DB / 회원상태: **초기화** (이관하지 않음, `storage/`는 빈 상태로 시작)
- 카카오톡 연동: **유지** (디스코드 채널 릴레이 방식 - 아래 "카톡 연동" 참고)
- 포링푸드(porning_food): **봇으로 합침** (`poring_food/`, 아래 "포링푸드" 참고 - 별도 프로젝트/cron/`/mnt/poring_food` 폴더 없음)
- BookOasis 대화방 플러그인: **폐기** (Firebase 브릿지 관련 코드 없음)
- 이미지 생성 백엔드: AI Horde만 사용 (구글 코랩 연동은 불편해서 제외)

## 구조
```
config/     설정 단일 진입점 (.env, mcp_servers.yaml)
core/       UserRef, 자율 응답 로직, 카톡 닉네임 파싱, 카톡 답장 전송, 동시성 워커풀
ai/         LLM 클라이언트, MCP 매니저, RAG 엔진, 프롬프트, 이미지 생성 엔진
cogs/       디스코드 이벤트/명령어 (1기능 1파일)
storage/    런타임 데이터 (git에 커밋되지 않음 - .gitignore 확인)
scripts/    배포/저장소 초기화 스크립트
deploy/     systemd 유닛 파일
```

## 새 GitHub 저장소로 초기 커밋
1. GitHub에서 빈 저장소를 먼저 만든다 (README/LICENSE 자동생성 없이 완전히 빈 상태로 - 이미 이 프로젝트에 README가 있음).
2. `./scripts/init_new_repo.sh git@github.com:<계정>/<새 저장소>.git` 실행.
   - `.env`가 실수로 커밋되지 않도록 이중으로 체크한다 (`.gitignore`가 1차 방어, 스크립트가 2차 확인).
   - `git init` → `git add .` → 초기 커밋 → `origin` 등록 → `git push -u origin main` 순서로 진행.

## 별도 도구: 토론 시뮬레이터 (`debate/`)
봇과 무관한 독립 스크립트. 정해 둔 인물들이 한 주제로 횟수 제한 없이 토론한다 (LiteLLM 등 OpenAI 호환 API, 표준 라이브러리만).
`python3 debate/debate.py debate/debate.json` - 자세한 건 [`debate/README.md`](debate/README.md).

## MCP 서버 설정 (`config/mcp_servers.yaml`)
- 이 파일은 git에 커밋되므로 **API 키/토큰을 직접 적지 않는다.** `PLEX_TOKEN: "${PLEX_TOKEN}"`처럼
  자리표시자로 쓰고 실제 값은 `.env`에 둔다 (`ai/mcp_manager.py`의 `prepare_server_config`가 치환,
  `.env`에 없으면 그 서버만 건너뛴다).
- `admin_only: true`를 붙인 서버(`filesystem`, `docker_local`, `docker_bookoasis`, `sqlite`)의 도구는
  이름과 상관없이 관리자만 실행할 수 있다 - `/mnt` 아래 `.env`, 컨테이너 환경변수, 전체 대화 로그처럼
  "조회"만으로도 민감한 정보에 닿기 때문이다.
- `llm_usage`(`scripts/llm_usage_mcp.py`, 도구 `get_llm_usage`): 날짜별 LLM 요청 수/토큰. 두 가지를 같이 준다 -
  `proxy` = LiteLLM 프록시 사용 기록 API(`/user/daily/activity`, 없으면 `/global/activity`, master 키 필요, 프록시에
  `DATABASE_URL`이 있어야 기록이 있음 - 같은 프록시를 쓰는 다른 서비스까지 전체), `bot` = 이 봇이 직접 센 것
  (`ai/llm_usage.py` → `storage/llm_usage.db`, 출처별: 채팅/포링푸드/MBTI/카톡통계/레드로이드). 프록시 조회가 안 돼도
  봇 숫자는 나온다. 응답에 키는 들어가지 않는다.
- **위험한 작업은 관리자도 확인 후 실행**: 서버 상태를 바꾸는 도구(`core/tool_policy.py` 기준 -
  컨테이너 정지, 파일 쓰기, 데이터 삭제 등)는 관리자 대화에서도 바로 실행되지 않는다. 봇이 실행할
  도구와 인자를 보여주고, 같은 채널에서 그 관리자가 3분 안에 `확인`이라고 답해야 실행된다(`취소`로
  취소). 관리자 대화에서도 LLM이 유튜브 자막·메모리 같은 외부 텍스트를 읽기 때문에, 거기 섞인
  지시로 위험한 작업이 실행되는 걸 막기 위한 장치다 (`core/pending_actions.py`).

## 서버 배포 (systemd)
1. 서버에 저장소를 clone하고 `.env`를 채운다.
2. `deploy/discord_bot_v2.service`를 서버 환경(`User`, `WorkingDirectory`, `ExecStart` 경로)에 맞게 수정한 뒤:
   ```bash
   sudo mkdir -p /var/log/discord-bot-v2 && sudo chown discordbot:discordbot /var/log/discord-bot-v2
   sudo cp deploy/discord_bot_v2.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now discord_bot_v2.service
   ```
3. 이후 업데이트 배포는 `scripts/git_pull_deploy.sh`가 `git pull` → 의존성 설치 → `systemctl restart discord_bot_v2.service`까지 처리한다 (서비스명이 위 유닛 파일과 일치해야 함).
   배포 중에 `scripts/sync_env.py --apply`도 돌아서, `env.example`에 새로 생긴 변수를 `.env`에 기본값으로 채운다
   (기존 값은 그대로, `.env`에만 있던 변수도 맨 아래에 그대로, 원래 파일은 `.env.bak.날짜시각`으로 백업). 끄려면 `SYNC_ENV=0`.
   직접 돌릴 때: `venv/bin/python scripts/sync_env.py`(바뀔 내용만 보기) / `--apply`(적용) / `--check`(새 변수 있으면 종료 코드 1).
   **.env 나누기** (`scripts/split_env.py`): 기본(봇·서버 관리) 변수는 `.env`, 포링 이야기(오아시스 거리 인물·장면·취미…) 변수는 `poring.env`로.
   변수를 읽는 코드를 훑어서 이야기 모듈만 읽는 변수를 `poring.env`로 보낸다 (LLM 모델·서버 조절·응답 확인·채우기·업데이트·다운로드 에이전트처럼
   서버 관리도 쓰는 것은 `.env`). `venv/bin/python scripts/split_env.py`(무엇이 어디로 가는지만) / `--apply`(나눔, 둘 다 `.bak.날짜시각` 백업).
   봇은 `.env` 다음에 `poring.env`를 읽고(같은 변수면 `.env` 값), 한 번 나눈 뒤에는 배포 때 `sync_env.py`가 둘 다 맞춘다(새 이야기 변수는 `poring.env`로).
   **안 쓰는 변수 정리**: `venv/bin/python scripts/prune_env.py`가 코드에서 더는 읽지 않는 `.env` 변수(와 겹쳐 적힌 변수의 앞엣것)를
   이름만 보여 주고, `--apply`면 지운다(`.env.bak.날짜시각` 백업, 그 변수의 설명 주석도 같이). 남길 것은 `--keep 이름,이름`.
   코드·설정 파일(*.py, *.sh, *.yaml …)에 이름이 나오는지로 가리고(테스트·문서·env.example만에 나오면 안 쓰는 것),
   라이브러리가 스스로 읽는 변수(프록시, 시간대, LLM 키 등)는 남긴다. 지운 뒤 봇을 다시 시작한다.

## 시작하기
```bash
cp .env.example .env   # 값 채우기
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## 카톡 연동 (디스코드 채널 릴레이 방식)
기존 봇과 동일한 방식을 그대로 씁니다 - **별도 수신 서버가 없습니다.**
실제 브릿지 코드(Flask 서버, 카톡→디스코드 웹훅 릴레이)를 검토해서 정확한 형식에 맞췄습니다.

- 브릿지가 카톡 메시지를 **`"{발신자명}//{방ID}//{유저ID}"`** 형식의 닉네임으로 인코딩해서
  디스코드 웹훅(스레드 지정 가능)으로 올려준다. 구분자는 `NICKNAME_DELIMITER`(기본 `"//"`).
- 브릿지는 카톡방(방ID)별로 다른 디스코드 스레드에 매핑해서 보낼 수 있고, 매핑 안 된 방은
  기본 스레드로 몰린다 — **한 스레드에 여러 방이 섞일 수 있음**. `KATALK_LINKED_CHANNEL_IDS`에는
  브릿지가 쓰는 모든 스레드 ID(매핑된 것 + 기본 스레드)를 넣어야 한다.
- `core/kakao_relay.py`의 `parse_kakao_author()`가 `message.author.name`을 뒤에서부터
  `rsplit`으로 파싱해서 카톡 메시지인지, 어느 방/유저인지 판별한다
  (`cogs/chat.py`의 `on_message`에서 호출).
- 봇의 답장은 디스코드 채널에도 보내고(`message.reply`), 동시에 `core/katalk_bridge.send_message()`로
  실제 카톡방에도 내보낸다. **원본 `katalk_webhook.py` 소스를 확보해서 그대로 이식 완료** —
  엔드포인트(`{KATALK_BRIDGE_URL}/reply`, 원본 하드코딩 값 `http://192.168.0.50:3000/reply`와
  정확히 일치)와 payload 형식(`{"type": "text"|"image", "room": room_id, "data": ...}`)을
  전부 원본과 동일하게 맞췄고, payload 구조까지 테스트로 검증했다. 원본은 curl 서브프로세스로
  쐈는데 여기서는 프로젝트 전역에서 쓰는 httpx로 동일한 JSON POST를 보낸다 (기능은 동일).
- 카톡 메시지 로그는 `core/conversation_store.py`가 SQLite(`storage/conversations.db`)에
  저장한다 (아래 "대화 맥락" 항목 참고).
- **입장/퇴장 피드, 닉네임 변경 알림, 채팅 머니 지급**: 원본 `app_kakao_handler.py`를 그대로 이식했다.
  - `core/kakao_feed.py` — `{"feedType"...}` 메시지를 파싱해서 입장(4)/퇴장(2) 환영·작별 인사를 만든다
    (`build_feed_reply`). 원본과 동일하게 피드 메시지는 여기서 처리가 끝나고 호출어/자율응답으로
    안 내려간다.
  - `core/nickname_watch.py` — 원본 `check_and_update_nickname.py`를 그대로 옮김. 카톡 발신자의
    닉네임 변경을 감지해서, 바뀐 경우에만 변경 이력을 담은 알림을 만든다 (`storage/nickname_detect/`에
    방ID_유저ID별 JSONL로 이력 저장).
  - `core/money_system.py` — 원본 `money_system.py`를 그대로 이식 (저장 폴더만 `storage/money/`로
    조정). 방ID+유저ID별 JSONL에 거래 기록을 append하고 마지막 줄을 최신 잔액/빚으로 취급한다.
    수익 발생 시 빚이 있으면 10% 자동 상환, 같은 날 채팅 보상은 한 줄로 합쳐서 파일 비대화를
    막고, 하루 한 번 100원 대출(`borrow_money`, 빚으로 잡힘) 기능도 포함되어 있다. `transaction()`은
    `(성공여부, 새 잔액 또는 메시지)` 튜플을 반환하지만 채팅 보상 호출부(`cogs/chat.py`)는
    원본처럼 반환값을 쓰지 않는다.
  - 카톡 일반 메시지(피드/명령어 제외)마다 닉네임 변경 체크 + 채팅 머니 10원 지급이 자동으로
    실행된다 (`cogs/chat.py`, 호출어/자율응답 여부와 무관하게 항상 실행 — 원본과 동일).

## 보조 디스코드 계정 (애순이 / 소라)
- 봇 프로세스는 하나다. 메시지 수신/명령어/판단은 아메하나 계정이 전부 하고, 애순이 페르소나로 정해진 답만
  두 번째 봇 계정(`AESUN_BOT_TOKEN`, `core/side_accounts.py`)으로 올린다: 카톡 연동 채널의 애순이 답장(디스코드 쪽
  표시, 원래 메시지에 답장으로), 포링푸드 매시 일지와 연재 드라마 장면.
- 애순이 계정은 이벤트를 처리하지 않아서 중복 응답이 없고, 명령어 등록이나 특수 권한(privileged intent)이 필요 없다.
  아메하나는 애순이 계정이 올린 메시지를 자기 메시지처럼 무시한다.
- 토큰이 없거나 로그인/전송이 실패하면(채널 미초대 등 403) 예전처럼 아메하나 계정으로 보낸다.
- 애순이 봇 초대 권한: View Channel / Send Messages / Send Messages in Threads / Read Message History
  (카톡 연동 채널이 스레드면 그 스레드에도 접근할 수 있어야 한다).
- 비공개 채널 권한: `venv/bin/python scripts/grant_channel_access.py` - 봇마다 서버/채널 접근을 진단하고, 서버에 없는 봇은
  초대 링크를 출력(초대 승인은 서버 관리자가 직접), 서버엔 있는데 채널이 안 보이는 봇은 권한 관리가 있는 봇이 채널 권한에
  추가(보기/보내기/기록 보기). `--check`는 진단만.
- 소라(`SORA_BOT_TOKEN`)는 지금 맡은 일 없이 로그인만 해 둔다(온라인 표시, `SORA_BOT_ACTIVITY`로 상태 메시지).
  나중에 일을 맡길 땐 `side_accounts.sora.send(...)`를 쓰면 된다.

## 대화 맥락 (SQLite)
- `core/conversation_store.py` — `storage/conversations.db` 하나에 모든 대화를 저장한다.
  카톡은 방(room_id), 순수 디스코드는 채널(`discord:{channel_id}`) 단위로 `conversation_key`가
  나뉜다.
- **저장 대상**: 카톡 연동 채널(`KATALK_LINKED_CHANNEL_IDS`)의 카톡 메시지 + `DISCORD_LOG_CHANNEL_IDS`에
  등록된 순수 디스코드 채널의 메시지. 둘 다 아닌 채널은 저장되지 않는다.
- 원래는 방별 JSONL 파일에 무한정 append하는 방식이었는데, "최근 N개 메시지"를 가져오려면
  매번 파일 전체를 읽어야 하는 게 문제였다. SQLite로 바꿔서 인덱스 조회 한 번으로 해결했고,
  나중에 오래된 데이터를 정리하고 싶어지면 `prune_older_than(days)` 하나로 가능하다 (지금은
  자동 호출 안 됨 - 필요해지면 스케줄러에 연결).
- `ai/rag_engine.py`의 `a_query(conversation_key, message)`가 응답을 만들 때마다
  `CONVERSATION_CONTEXT_LIMIT`(기본 12개)만큼 최근 메시지를 불러와 LLM에 대화 맥락으로 먼저
  넣어준다 — 아메하나가 직전 대화 내용을 참고해서 답하게 하려는 목적. 카톡/디스코드 모두 같은
  구조를 쓴다.
- 봇 자신의 답장(`direction='out'`)도 저장되기 때문에, 맥락에는 "무슨 말을 들었고 내가 뭐라고
  답했는지"가 둘 다 들어간다.

## 자율 응답 (시간 기반, 카톡/디스코드 공용)
- `core/autonomous_reply.py`가 기존 봇(`app.py`의 `_handle_auto_response`/`_should_skip`,
  호출어 감지)을 그대로 이식한 곳. 로직 값(호출어, 쿨다운, 확률)은 바꾸지 않았다.
- **호출어**: "하나야"가 있으면 무조건 응답. "아메하나야"/"아메하나"/"하나"도 넣어봤는데
  "하나"가 부분 문자열로 걸리다 보니 "아메리카노 하나 주세요", "오늘 하나만 살게요" 같은
  무관한 대화에도 반응하는 오탐이 심해서, 최종적으로 "하나야" 하나로만 좁혔다.
- **이어지는 대화**: 호출어로 부른 사람은 그 뒤 `CALL_FOLLOWUP_SEC`(기본 300초 = 5분) 동안
  호출어 없이 말해도 응답한다. 같은 채널의 같은 사람(카톡은 같은 방의 같은 회원)에게만 적용되고,
  말할 때마다 창이 다시 5분으로 늘어난다. `0`이면 끈다.
- **일반 메시지**: `AUTO_REPLY_TRIGGER_KEYWORDS`(기본 "아메하나,똑똑,안녕")가 있으면 바로,
  없으면 쿨다운(`AUTO_REPLY_COOLDOWN_SEC`, 기본 60초) + 확률(`AUTO_REPLY_PROBABILITY`, 기본 3%)을
  둘 다 통과해야 참견.
- **상태 공유**: 마지막 참견 시각과 활성 채널 집합이 모듈 전역이라, 카톡이든 디스코드든 같은
  `on_message`(`cogs/chat.py`)를 타기 때문에 자연히 공유된다 — 기존 봇과 동일한 동작.
- **직전 메시지가 봇이면 스킵**: `channel.history()`로 확인 (`cogs/chat.py`의 `_should_skip`).
  카톡 메시지도 결국 같은 디스코드 채널의 메시지라서 별도 처리가 필요 없다.

## 포링푸드 - 출판사 「(주)ZEEPS」 이야기 (2026-11 새로 시작, 예전 마법 판타지 「오아시스 마을」을 대신함)
- **세계 설정** (`poring_food/worldcfg.py` 한 곳에서 이름과 세계 규칙 `WORLD_RULE`을 정한다): 지금의 한국, 서울 변두리 '오아시스 거리'의
  작은 출판사. 애순이가 3대째 이어 온 동네 책방 자리에 (주)ZEEPS를 차렸고, 같은 거리에 서점 **BookOasis 3D 서재**(bookoasis_3d)가 있어
  새로 나온 책·웹툰·영상이 그리로 배달된다(아래 "BookOasis 3D 서재 연결"). 마법·몬스터 같은 판타지는 없다.
  | 영역 | 실제 서비스 | 이야기 속 모습 | 사람 |
  |---|---|---|---|
  | 📚 ZEEPS 편집국 | 북오아시스 | 책·웹툰·오디오북 출간, 성인 서고(19금 라인 - 제목 없이), 북디자인·복원, 독자센터, 서점 낭독회 | 애순이(대표 겸 편집장), 윤채아(성인 서고 편집자), 강태오(제작·물류), 정하린(입고·제작), 송다은(독자센터), 최준혁(북큐레이터), 장만석(북스타 파견 감사역) … |
  | 🎬 ZEEPS 영상콘텐츠팀 | Plex/Tautulli | 원작 영상화·시사회·스트리밍 송출 + 사옥 1층 카페 '오후세시' | 소라(카페 사장·바리스타), 이나연(영상 PD), 배수진(팀장), 문하늘(홍보·시사회), 백상만(투자사 감독관) … |
  | 🏙️ 오아시스 거리 | 서버 상태/LLM 사용량/뉴스 | 사옥 시설관리팀 + 거리 가게들 (CPU=서버 부하, 디스크=지하 물류창고, 가동=서버실 안정, 컨테이너=모니터링, LLM 요청/토큰=AI 어시스턴트 사용량, 뉴스=업계 소문) | 권태준(시설관리팀장), 권지아(서버 관리자), 구영철(상가번영회장), 안대풍(건물주), 민재현(해결사 프리랜서), 하수아(약사), 선기철(주점 사장) … |
  두 부서는 실적과 예산을 두고 경쟁하면서 같은 서버실/지하 물류창고/관리비를 나눠 쓴다. 부서 안의 일은 그 부서 사람만
  알고(정보 칸막이), 서버실/거리 일은 모두가 안다. 조직도의 `rank`(사원~부장)는 급여/위계용으로 남기고, 화면과 프롬프트에는 직업
  `job`이 나온다(대화 머리줄 예: `(거리 시설관리팀 시설관리팀장) 🔮 메신저 · 14:36 · 권태준 → 권지아`). 멀리서 하는 대화는 메신저,
  단톡방은 편집국/영상팀/사내 단톡방. 모든 판단/장면/세계 엔진 프롬프트에 `WORLD_RULE`(판타지 없음)이 붙는다.
- **처음부터 다시 시작**: 예전 판타지 기억·연대기가 섞이지 않게, 배포 뒤 한 번 `venv/bin/python -m poring_food.reset_world --yes`
  (기억·관계·연대기·이야기 상태를 백업 후 비우고 오늘을 1일차로 - 인물·계정·캐시는 그대로).
- **채널 하나로 통일** (`PORING_ONE_CHANNEL`, 기본 켬): 매시 일지/장면, 에이전트 대화, 편집국 단톡방(📚)/영상팀 단톡방(🔮)/
  사내 단톡방(🏰)이 모두 에이전트 대화 채널(`PORING_AGENT_CHANNEL_ID`, 비우면 `PORING_DISCORD_CHANNEL_ID`) 하나에
  머리줄로 구분돼 올라간다. 예전처럼 채널을 나누려면 `PORING_ONE_CHANNEL=0`.
- **영상 알림 웹훅**: `PORING_WEBHOOK_PORT` + `PORING_WEBHOOK_TOKEN`을 넣으면 봇이 `POST /plex`(헤더 `X-Poring-Token`)를 받아
  Tautulli가 재생 시작 순간 보내는 알림으로 영상 알림을 올린다(JSON 형식은 `plex_watch.TAUTULLI_BODY` - 시청자 계정은 안 보냄).
  켜져 있으면 1분 확인은 10분(`PORING_PLEX_WATCH_FALLBACK_SEC`)마다 웹훅이 빠뜨린 것 줍기용으로만.
- **편집국 독자 알림** (`poring_food/book_watch.py`): 북오아시스엔 웹훅이 없어서 10분(`PORING_BOOK_WATCH_SEC`)마다
  `run_readonly_query`로 서재별 `user_progress` 최근 20건(책/쪽수/마지막 읽은 시각, 계정은 안 가져옴)을 본다. 새로 읽은 기록이
  있으면 애순이가 사내 단톡방에 📚 한마디(같은 작품은 3시간에 한 번, 시간당 3개, 자는 시간엔 기록만, 처음은 기준만).
  성인 서재는 제목 없이 "성인 서고에 손님"으로 윤채아가 편집국 단톡방에만 - 거리 사람 판단에는 안 들어간다.
- **사옥 설비 배치 판** (`poring_food/decor.py`, 예전 골목 꾸미기 판): 오아시스 거리를 칸으로 나눈 판(전체 64x40 - 지금은
  "오아시스 거리 사옥 앞" 구역 20x12만 열림, 거리가 넓어지면 `decor.open_district("upper"|"market"|"river"|"west")`로 북쪽 서버실길/
  동쪽 시장길/남쪽 강가/서쪽 큰길를 같은 판에 이어 붙인다)에 인물들이 방화벽/모니터링/자동 차단 스크립트/메인 서버/조명/비상등/부하 분산기/응원 벽화/
  휴게실 화분/출입 통제선을 세우고, 고치고, 치운다. 놓는 건 인물만 - 민재현(설치·수리, 품삯 2만 원), 권태준(방화벽/모니터링/자동 차단 스크립트/부하 분산기/비상등),
  권지아(메인 서버/조명), 구본우(응원 벽화), 구영철 번영회장(설치·수리), 안대풍 건물주(철거 → 거리 사건). 매시 판단 응답에 `decor` 한 칸이
  붙는 것뿐이라 LLM 호출은 안 늘고, 자리는 "어디 근처"(서쪽 출입구/편집국/영상팀/메인 서버/시장 입구…)만 고르면 가장 가까운 빈칸에
  놓인다(트래픽이 들어오는 가운데 거리 길 위와 건물 칸엔 못 놓음). 돈은 설비 기금(시작 30만 원, 거리 회의비 하루 2만 원)에서.
  매일 닳고(자동 차단 스크립트/비상등/휴게실 화분은 빨리), 비 오면 휴게실 화분/출입 통제선이 살아나며, 낡거나 망가지면 거리 사건. 한 사람 하루 1번, 거리 하루
  4번. 인물들은 판단 때 [사옥 설비 배치]를 보고, 바뀐 날은 저녁 20시(`PORING_DECOR_RENDER_HOUR`) 회차에 판 그림을 올린다.
  관리자는 `/포링푸드골목`으로 언제든 판 그림 + 설비 기금/놓인 것과 상태/손봐야 할 것/최근 기록을 본다(나에게만 보임).
  판 그림에는 지금 깨어 있는 사람이 어디 있는지도 나온다 - 장소/거리 길마다 인원 배지, 오른쪽 "지금 어디에"에 인물 이름(배경 인물은 수만).
  이 판이 밤마다 장애 비상을 막는 대응력이 된다(아래 장애 비상).
- **장애 비상** (`poring_food/raids.py`): **예기치 않은 비상 호출** - Plex/YM_PLAYER로 영상(영상)이 상영되는 중에 서버 부하(CPU 지수)가
  갑자기 치솟으면(최근 1분 값 ≥ `PORING_RAID_SURGE_MIN` 70%이고 5~15분 전보다 `PORING_RAID_SURGE_RISE` 20%p 넘게 상승) 서버 리소스가
  영상팀으로 쏠려 서버실이 버거워진 틈에 사고가 불시에 터진다(출판사의 '장애 비상' 밤). 봇 load_guard가 매분 확인, 비상 호출 뒤 `PORING_RAID_COOLDOWN_MIN`(180)분은 쉬고
  하루 최대 `PORING_RAID_DAILY_MAX`(3)번. 위험도에 치솟은 지수·오른 폭·상영 수가 크게 더해진다. 예전처럼 매일 밤 고정 장애 비상을 원하면
  `PORING_RAID_MODE=nightly`(`PORING_RAID_HOUR` 기본 22시).
  위험도(0~100)는 실제 수치로 정하고 **어떤 사고가 얼마나 크게 터지는지**를 가른다 - 서버 부하(서버 CPU), 서버 장애 흔적(멈춘 서비스/
  최근 재가동), 불 꺼진 모니터링(멈춘 컨테이너), 날씨(비/눈/한파), 그날의 운(날짜로 고정 0~25). 위험도 0~34 문의 폭주, 35~ 댓글·DM 폭탄,
  50~ 동시 접속 폭주, 65~ 연쇄 마감 사고, 78~ 대형 서버 장애, 90~ 전사 비상. 사고 규모는 거리 평균 레벨 1당 +7%씩 같이 커진다.
  대응력 = 설비 배치 판 시설(종류 x 상태) + 대응 인원(복구할 수 있는 에이전트 - 권태준/민재현/권지아/서경호/애순이…, 자다가도
  호출에 나오지만 절반, 체력만큼, 경력 레벨만큼) + 돕는 사람(엔지니어가 아니어도 깨어 있으면 문의 응대/공지/커피 나르기) + 지원 인력 10
  + 사기(지난 하루 영상/편집국 독자 알림). 대응력/규모로 완벽 방어/복구 성공/진땀 복구/서비스 중단 → 서쪽 출입구와 거리 길에 가까운 설비부터
  망가지고, 성과급(비상 수당)은 설비 기금으로, 복구한 사람은 체력/자신감/스트레스가 바뀌고 진땀 복구/중단이면 몸살 난 사람이 나온다(약사 하수아가
  돌봄). 기억/연대기/거리 사건으로 남고 채널에 "🚨 장애 비상" 이야기(LLM 1회, 실패하면 정해진 글)와 숫자 한 줄 + 🎉 레벨업.
  인물들은 [트래픽 기상도](불시 비상 호출 모드에선 '상영 중 부하가 치솟으면 언제든 온다', nightly 모드면 낮 12시부터 예상 사고)과 [최근 장애 비상]을 본다.
  관리자는 `/포링푸드비상`으로 예보/최근 밤들/경력 레벨 순위, `지금=True`로 바로 장애 비상(시험용). `PORING_RAID_THRESHOLD`를 올리면
  그 위험도 미만인 밤은 "🌙 조용한 밤"(기본 0 = 매일), 끄려면 `PORING_RAIDS=0`.
- **경력 레벨** (`poring_food/levels.py`): 장애 비상에서 복구한 사람은 결과별 경험치(완벽 방어 30 ~ 서비스 중단 12) + 사고 규모 보너스, 그날 가장 힘을
  많이 낸 MVP +15, 돕는 사람은 절반, 약사는 몸살 난 사람 1명당 10, 설비를 세우거나 고친 사람은 8. 다음 레벨까지 80 x 지금 레벨,
  레벨당 장애 비상 때 힘 +8%. Lv.5 주임 / Lv.10 선임 / Lv.20 수석 / Lv.30 전설의 해결사 칭호. 판단 때 [내 경력 레벨]을 보고, `/포링푸드명단`에
  `Lv.N`이 붙는다. 시뮬레이션(60일, 평온한 서버): 시설 없으면 대부분 진땀 복구, 보통이면 복구 성공, 튼튼하면 복구 성공/완벽 방어, 주력은 Lv.6~8.
- **원고 입고 대기열** (`poring_food/gdw_queue.py`, 봇 `gdw_queue_watch` 5분마다): bookoasis_assistant의 드라이브 변경 감시(GDW)에
  밀린 일을 그쪽 MCP의 `gdw_status`로 읽어 세 가지로 보여 준다 - ① 원고 운반 담당의 지금 상태에 "입고 대기 12건(가장 오래된 것 35분) ·
  실패 3건"이 붙어 매시 판단과 대화에 나온다 ② 대기가 밀리거나(30건·1시간 / 150건·3시간) 실패가 쌓이거나(10건) 워커가 멈추면 채널에
  한 번 알리고 담당자들이 바로 반응한다(풀리면 한 번 더) ③ `gdw_queue.summary()`로 지금 숫자를 그대로. `PORING_ASSISTANT_URL`과
  `PORING_ASSISTANT_MCP_TOKEN`이 있어야 켜진다.
- **부하의 원인 가리기** (`poring_food/loadcause.py`): 서버 조절이 매분 CPU를 많이 쓰는 프로세스(`ps`)·컨테이너 이름을 낱말로 묶어
  왜 바쁜지를 나눈다 - 📚 웹툰·원고 내려받기(bookoasis_assistant) / 📥 Plex 영상 내려받기·입고(flaskfarm·rclone·라이브러리 스캔) /
  📤 텔레그램 자동 올리기 인코딩(YM_PLAYER·짐꾼의 ffmpeg - 명령줄의 `-progress pipe:1`로 재생 변환과 가림, 가장 낮은 우선순위라
  재생을 막지 않음) / 🎬 영상 재생(Plex 변환·YM_PLAYER) / 🛡️ 보안 점검(ClamAV). 경보를 올릴 때 글에 원인과 그에 맞는 대처가 붙고, 그 원인을 맡은 담당자
  (웹툰 = 원고 운반·서가, 입고 = 배급·업로드, 재생 = 시청 담당)가 바로 반응한다. 재생 중이면 원인을 만든 쪽을 한 단계 일찍(3단계부터),
  버벅임을 기다리지 않고 늦춘다(웹툰 → 원고 운반 봇, 입고 → 업로드 대역폭). 재생이 원인이면 재생은 건드리지 않는다.
  원인은 10분 동안 붙들어 깜빡이지 않게 하고, `PORING_LOADSHED_CAUSE_ACT=0`이면 이른 조치만 끈다.
- **서버 조절 - 실제 부하 줄이기** (`poring_food/loadshed.py`, 봇 `load_guard` 매분): 「집스거리 서버 관리 가이드 v1.0」의 단계 방식.
  목표 위계: 1) 영상 재생(Plex/YM_PLAYER/SHYNI)과 책·웹툰 열람(북오아시스)이 절대 끊기지 않게 2) 부하 지수 95% 아래
  3) 그 안에서 자료를 최대한 DB에 올리기(짐꾼 bookoasis_assistant는 끄지 않고 늦추기만 - 진행 중인 회차는 끝까지).
  - 시청 경로/보호 대상(`PROTECTED`: bookoasis·bookoasis_mariadb·bookoasis_redis·Plex(스캐너 포함)·Tautulli(시청 집계)·shyni·YM_PLAYER·flaskfarm(IPTV 경로라
    컨테이너 단위 금지)·rclone·vaultwarden·litellm)은 .env에 적어도 절대 안 건드린다. 예전 버전이 걸어 둔 mariadb/flaskfarm 상한과
    Plex 스캐너 nice, tautulli 정지는 배포 직후 첫 측정에서 원래대로 되돌린다.
  - 부하 지수 = max(CPU us+sy(nice 제외), 메모리 %, I/O 압박 PSI some avg10) - etc는 이 서버 `/proc`, plex01은 ssh. 
    `PORING_LOADSHED_ZEEPS_SSH`가 있으면 호스트 zeeps도 재서 함께 반영(읽기만).
  - 단계: 5분 평균(재생 중이면 1분 값, 1분마다 한 단계씩 올림 - 내릴 땐 10분 평균), 재생 여부(Plex 세션)에 따라 기준 두 벌.
    | 단계 | 재생 없음 (`PORING_LOADSHED_STAGES`) | 재생 중 (`PORING_LOADSHED_STAGES_PLAY`) | 하는 일 |
    | --- | --- | --- | --- |
    | 0 | 70% 미만 | 65% 미만 | 아무것도 안 함 (자료 등록 최대) |
    | 1 | 70% | 65% | 놀고 있는 docker-warproxy 정지, ClamAV CPU 25% |
    | 2 | 75% | 70% | 돌고 있는 ClamAV 정기 스캔 중단 |
    | 3 | 80% | 75% | 추가 조치 없음 (방어 대기) |
    | 4 | 93% | 85% | 재생이 버벅일 때만 짐꾼 늦춤 (CPUWeight 30, 끄지 않음) |
    | 5 | 96% | 90% | 재생이 버벅일 때만 짐꾼 더 늦춤 (15), 채널에 ⚠️ |
    짐꾼은 "재생 중 + 그 재생이 버벅임"일 때만 늦춘다 - 버벅임 = Plex 플레이어가 버퍼링 중이거나 변환 속도가 1.0(실시간) 미만,
    또는 YM_PLAYER(1.1.52~) `/api/activity`의 최근 5분 끊김(stalls)·재연결(retries)이 0보다 큼 (한 번 보면 10분 유지). 아무도 안 보거나 잘 나오면 단계가 높아도 그대로(자료 등록이 먼저), 다시 버벅이면 쿨다운 없이 바로 양보.
    PSI(cpu>10·io>10·memory>1)가 절반 넘게 울리면 한 단계 더. 한 번에 한 단계씩(5분 간격), 5단계 기준 이상 급등이면 바로 5단계.
    내릴 때는 10분 평균이 지금 단계 기준보다 3%p 낮으면 한 단계씩.
    CPU는 지난 측정부터 지금까지(1분)의 평균.
  - 조치: 1단계~ 놀고 있는 희생 가능 컨테이너 정지(기본 etc `docker-warproxy`, ttl 6시간) + 방역관 CPU 25%, 2단계~ 정기 스캔 중단,
    4단계~ 짐꾼 `bookoasis_assistant.service` CPUWeight 30(5단계 15, 끄지 않음, `PORING_LOADSHED_PLEX01_UNITS`, ttl 2시간),
    4단계~ rclone 업로드만 `5M:off` 제한(`PORING_LOADSHED_RCLONE_RC`가 있을 때). 5단계나 95% 초과면 채널에 ⚠️. 복구는 조치의 역순.
  - **시청 현황**: 대화로 "지금 몇 명 보고 있어?"라고 물으면 아메하나/애순이가 `get_watching_now` 도구로 답한다(누구나).
    `/시청현황`(관리자)도 같은 내용 - 지금 재생 중인 수만 (Plex 종류별 + YM_PLAYER 텔레그램/IPTV 중계, 제목·계정 없음)과 지금 단계.
  - **재생 여부**: Plex 세션(Plex 앱 + YM_PLAYER의 Plex 재생) + YM_PLAYER `/api/activity`(텔레그램/IPTV·라디오 중계·팟캐스트 스트림 수, 숫자만).
    YM_PLAYER는 `scripts/patches/ym_player-activity.patch`를 적용하고 `MP_ACTIVITY_TOKEN`을 정한 뒤, etc `.env`에
    `PORING_YMPLAYER_URL=http://<plex01>:8899` / `PORING_YMPLAYER_TOKEN=<같은 값>`. 원본 주소로 바로 트는 IPTV는 안 보인다.
  - **서비스 응답 확인** (`poring_food/uptime.py`, `PORING_UPTIME`, 기본 켬): 부하나 컨테이너 상태와 따로, 사용자가 쓰는 곳이
    **지금 응답하는지** 매분 직접 묻는다 - YM_PLAYER(`PORING_YMPLAYER_URL` `/api/auth/state`), Plex(`PLEX_URL` `/identity`),
    북오아시스(`PORING_BOOKOASIS_URL`), 북오아시스 어시스턴트(`PORING_ASSISTANT_URL` `/healthz`), 그 밖(`PORING_UPTIME_EXTRA="IPTV=http://…"`).
    3번 연속(약 3분) 응답이 없거나 5xx면 채널(🛰️ 모니터링)과 관리자 카톡방에 ⛔, 계속이면 3시간마다 다시, 돌아오면 ✅(몇 분 멈췄는지).
    5분째 5초 넘게 걸리면 🐢 한 번. 주소가 없는 서비스는 확인하지 않는다. `/서비스상태`(관리자)로 지금 결과(응답 시간)를 본다.
    MCP 서버 연결은 `/mcp상태`(관리자): 서버마다 부팅 때 결과(도구 수·실패 까닭), LiteLLM 게이트웨이 경유 여부, 열어 둔 세션 상태, `확인: 지금 물어보기`면 지금 응답·걸린 시간.
    **자동 복구** (`PORING_UPTIME_AUTORESTART`, 기본 켬): 3번 연속 응답이 없으면 그 서비스만 plex01에서 다시 시작한다
    (YM_PLAYER `systemctl restart ym_player`, Plex `systemctl restart plexmediaserver`, 북오아시스 `docker restart bookoasis`,
    어시스턴트 `systemctl restart bookoasis_assistant` - `PORING_UPTIME_RESTART="이름=명령;이름="`으로 바꾸거나 끔).
    응답하지 않는 서비스는 이미 아무도 못 쓰므로 재생 여부와 상관없이, 다시 시작 사이 15분·하루 3번까지 - 넘으면 🧯 관리자에게.
  - **채우기 운영** (`poring_food/fill.py`, `PORING_FILL`, 기본 켬, 5분마다, LLM 없음): 서버 조절이 '바쁠 때 늦추기'라면 이건
    '한가할 때 다 돌리기'. 재생 중이면 텔레그램 인코딩 우선순위를 낮게(재생 변환이 먼저), 재생이 끝나고 10분(`PORING_FILL_IDLE_MIN`)
    지났고 서버가 2단계(`PORING_FILL_MAX_STAGE`) 이하면 인코딩 우선순위 보통(가장 빠름), rclone 업로드 속도 제한 풀기(서버 조절이
    늦추는 중이 아닐 때), 웹툰 다운로더가 놀고 있으면 전체 실행(3시간에 한 번까지). 바뀔 때만 쓰고 한 일만 채널(⚙️ 운영)에 알린다.
    웹툰 동시 수·일정, 텔레그램 규칙·시간대는 건드리지 않는다. `/서비스상태`에 지금 모드가 나온다. BOA 2.79.7+ 필요.
  - **LLM 운영자** (`poring_food/ops_agent.py`, `OPS_AGENT`, 기본 켬): 규칙(자동 복구·되돌리기)으로 못 푼 문제 - 자동 복구 한도,
    다시 시작 실패, 업데이트 실패·되돌리기 실패 - 가 생겼을 때만 그 서비스의 최근 로그(plex01 journalctl/docker logs)·디스크·메모리·
    경보 단계를 한 번 보고 원인과 관리자가 할 일을 🩺로 알린다. 서버를 직접 바꾸지는 않는다. 하루 6번(`OPS_AGENT_DAILY_MAX`),
    같은 서비스·같은 문제는 6시간에 한 번, 모델은 `OPS_AGENT_MODEL`(비우면 기본). 로그 속 토큰·비밀번호 같은 값은 가리고 보낸다.
  - **하루 운영 요약** (`poring_food/ops_digest.py`, `OPS_DIGEST`, 매일 `OPS_DIGEST_HOUR`(9)시, LLM 없음): 서비스 상태(오늘 자동 복구·멈춘 분),
    채우기 모드, 지난 24시간 받은 웹툰 회차(네이버/카카오), 텔레그램 진행 목록·다시 시도·올림/실패, 원고 입고 대기·실패,
    업데이트·실패·관리자 확인 기다림, 운영자 진단 수를 ⚙️ 운영 채널에 한 번.
  - **서버 관리와 이야기 따로 켜기** (`SERVER_OPS_ENABLED`, 기본 켬): `PORING_FOOD_ENABLED=0`으로 이야기(매시 회차·인물 대화·
    장면·취미)를 꺼도 서버 조절·응답 확인과 자동 복구·원고 입고 대기열·다운로드 에이전트(1시간마다 직접 판단)·앱 업데이트는 돈다.
    이때는 인물 회의(서버 관리 대화·부하 대책 회의·기다무 시간대 회의)와 인물 세계 반영·비상 호출은 하지 않는다.
  - **부하 대책 회의** (`PORING_LOADSHED_COUNCIL`, 기본 켬): 경보가 2단계(`PORING_LOADSHED_COUNCIL_STAGE`) 이상으로 오르면 30분에 한 번,
    담당자들이 자기 시설이 부하에 얼마나 원인인지 숫자로 **보고**하고(서버 담당 권지아 - 호스트 전체에서 CPU를 쓰는 곳, 원인을 맡은 담당,
    시청 담당 소라) 대표 **애순이가 지시**한다: 원인을 만든 쪽(웹툰 내려받기 → 원고 운반 봇, 영상 입고 → 업로드)을 지금 늦출지, 지켜볼지.
    이 지시가 60분 동안 실제 조치를 바꾼다 - 늦추라고 하면 재생이 버벅이기를 기다리지 않고 한 단계 일찍, 재생이 없어도 4단계부터 늦추고,
    지켜보라고 하면 원인 때문에 미리 늦추지 않는다(버벅이면 늦추는 기본 규칙은 그대로). 보호 목록·ttl·복구 순서는 지시로도 못 넘고,
    회의가 실패하면 예전 자동 규칙대로 돈다. 회의는 매분 측정과 따로 돌아 측정·조치를 막지 않는다.
  - **방역관(ClamAV, 호스트 zeeps)**: 봇은 호스트에 셸을 받지 않는다. `scripts/zeeps/install.sh`를 호스트에서 root로 한 번 실행하면
    1) `village-gate.sh`(가이드 6.3)와 `village-ctl.sh` 설치, 2) ClamAV·정비 타이머에 드롭인(`/etc/systemd/system/<unit>.d/10-village.conf` - 10-이라 봇의 런타임 제한이 이보다 나중에 적용,
    원본 유닛은 그대로): `ExecCondition=village-gate.sh <최대 단계>`(risk-scan 1, deep-scan/freshclam/feed-update/malware-watch 2,
    apt-daily 1, pve-daily-update/dpkg-db-backup 2) + 상시 상한(스캔은 CPUWeight 10·CPUQuota 60%·MemoryHigh 1500M·MemoryMax 2200M·
    RuntimeMaxSec). 봇 공개키는 `command="/usr/local/sbin/village-ctl.sh",no-pty,...`로 묶어 `probe`/`top`/`stage N`/`status`만 된다.
    `top`은 호스트 전체에서 CPU를 쓰는 곳(게스트 CT/VM별 합계 + 상위 프로세스 이름, 1초 측정, 읽기만)을 낸다 -
    서버 조절의 부하 원인 가리기와 디스코드 AI의 `get_host_load`(서버 상태 MCP)가 이걸로 **호스트 기준**으로 이야기한다.
    이 기능을 쓰려면 호스트에서 `bash install.sh`를 한 번 더 실행해 village-ctl.sh를 새로 깔아야 한다 (안 하면 예전처럼 각 서버 안에서만 본다).
    etc `.env`에 `PORING_LOADSHED_ZEEPS_SSH=root@<zeeps>`를 넣으면 매분 호스트 부하도 재고(`probe`) 지금 단계를 보낸다(`stage N`):
    1단계~ 방역관 CPUQuota 25%·CPUWeight 5, 2단계~ 돌고 있는 정기 스캔(risk/deep) 중단(다음 타이머 때 게이트가 다시 판단),
    0단계면 60%로. 실시간 감시(malware-watch)는 멈추지 않는다. 봇이 멈춰 단계 파일이 10분 넘게 안 바뀌면 게이트가 호스트 PSI로 직접 판단.
    + 매시 빠른 검사(`clamav-risk-scan`)는 `village-quick-gate.sh`로 임시 폴더(/tmp /var/tmp /dev/shm)에 지난 검사 뒤 새 파일이
    있을 때만 (하루 한 번은 전체) - 한 번에 CPU 약 1분·메모리 1GB(대부분 서명 DB 로딩)를 아낀다. 서명 업데이트는 6시간마다.
  - **zeeps_member 로컬 스테이징(호스트 zeeps, 선택)**: 북오아시스가 rclone 마운트에서 읽기를 기다리는 것을 줄이려고 `scripts/zeeps/staging.sh`가
    mergerfs로 `/mnt/staging/zeeps_member`(로컬, 1순위) + 기존 rclone `/mnt/zeeps_member`(2순위)를 `/mnt/zeeps_merged`로 합친다.
    새 파일은 로컬에 바로 써지고 바로 읽히며, `village-mover.timer`가 1시간마다 30분 넘게 안 바뀐 파일을 올리고(08~01시 5MB/s,
    01~08시 무제한, 서버 3단계 이상이면 미룸) rc로 그 폴더 목록을 새로 고친 뒤 원격에 같은 크기로 보이는 것만 로컬에서 지운다.
    기존 rclone 마운트·서비스와 gds2는 그대로. `install`(합친 폴더+타이머, CT105는 아직 그대로) → 확인 → 시청 없을 때 `switch`
    (CT105 mp1 원본만 `/mnt/zeeps_merged`로 바꾸고 재시작, CT 안 경로는 `/mnt/zeeps_member` 그대로) / `status` / `uninstall`
    (남은 파일을 전부 올린 뒤 mp1 원래대로). 설정은 `/etc/village/staging.conf`.
  - **시설 담당** (`poring_food/stewards.py`): 인물 한 명이 실제 프로그램 하나를 책임진다 - 애순이(전체 조정), 소라(Plex 시청),
    이나연(flaskfarm - plex_mate rclone 새로 고침·GDS), 정하린(북오아시스 서가·MariaDB·스캐너), 강태오(bookoasis_assistant 웹툰
    다운로드), 이나연(YM_PLAYER), 배수진(Tautulli), 권지아(서버 조절), 고민수(LiteLLM), 서경호(vaultwarden), 탁기범(docker-warproxy),
    류하은(ClamAV), 민재현(zeeps_member 업로드). 담당자는 매시 판단에 자기 시설과 실제 상태가 들어가 자기 시설을 챙기고, 서버 조절이
    자기 시설을 늦추면 바로 반응해 시청 담당(소라)과 아웅다웅한다. 기다무 시간대·앱 새 버전처럼 실제로 정할 일은 **시설 조율**:
    관련 담당자가 돌아가며 자기 시설 입장(숫자 근거)을 말하고 애순이가 목표 순서대로 결론(JSON) - 그 결론도 코드 안전장치를
    통과해야 실행된다. 담당자가 교대로 쉬면 같은 소속 사람이 대신. `.env` `PORING_STEWARDS="ff=이나연,bookoasis=정하린"`. 도구 `get_town_stewards`.
  - **기다무 충전 시간대** (`poring_food/waitfree.py`): 서버 조절이 매분 시간대별 부하 지수·재생 여부를 남기고(최근 14일,
    `loadshed.json`의 `hourly`), 가장 한가한 연속 10시간(점수 = 지수 + 재생 비율×40)을 추천한다. 대화 도구
    `get_download_plan`(추천·시간대별 표·최근 7일 다운로드 수) / `preview_waitfree_window`(미리 보기) /
    `set_waitfree_window`(관리자 + 확인 뒤) - plex01에서 짐꾼을 멈추고 `python3 -m wtm.shift_waitfree --spread 시작 끝 --apply`
    후 다시 켠다. 재생 없음 · plex01 2단계 이하 · 지난 적용 뒤 20시간 · 4~16시간일 때만. 작품 제목 줄은 지우고 숫자만.
    **자율**: 봇이 30분마다 보고 하루 한 번, 짐꾼 담당 인물(BOOK 기관 첫 사람)이 근거(위 표·추천·지난 적용·최근 7일 다운로드 수·
    추천 미리 보기)를 받아 LLM으로 바꿀지 정한다 → 정하면 같은 안전장치를 통과할 때만 적용하고 💠 서버 조절 채널에 판단·이유·결과를
    알린다(기억에도 남김). 기록이 3일 미만이거나 추천이 지금 시간대와 같으면 LLM을 부르지 않고, 재생 중/단계 높음이면 30분 뒤 다시.
    끄려면 `PORING_WAITFREE_AUTO=0`.
    경로가 다르면 etc `.env`에 `PORING_BOOKOASIS_ASSISTANT_DIR`(기본 /opt/bookoasis_assistant)·`PORING_BOOKOASIS_ASSISTANT_UNIT`.
  - **앱 자동 업데이트** (`poring_food/updater.py`, 🛠️ 시설 정비): 30분마다 plex01에서 `git fetch`로 새 버전을 본다 -
    북오아시스(`/root/docker/BookOasis_stable`, `./update.sh`, 새 CHANGELOG 줄), YM_PLAYER(`/mnt/ym_player`, `git pull --ff-only` +
    `.venv/bin/pip install -r requirements.txt` + `systemctl restart ym_player`), 짐꾼(`/mnt/bookoasis_assistant`, 같은 방식 - pip는 `venv/bin/pip`,
    2.53.0부터 텔레그램 자동 올리기가 aiohttp·telethon을 써서 pip 없이 다시 켜면 그 모듈이 꺼진 채로 돈다), 3D 서재(`/mnt/bookoasis_3d`, `git pull` + `venv/bin/pip install -r requirements.txt` +
    `systemctl restart bookoasis_3d`, 새 CHANGELOG 줄 - 경로는 `PORING_UPDATE_BOOKOASIS_3D_DIR`),
    Plex Media Server(apt로 깐 `plexmediaserver`만 - Plex의 새 apt 저장소 `https://repo.plex.tv/deb/`(`/etc/apt/sources.list.d/plex.list`)만
    `apt-get update` 하고 설치 후보가 깔린 것보다 높으면 `apt-get install --only-upgrade`, 04~08시(`PORING_UPDATE_PLEX_HOURS`)에만.
    저장소는 plex01에서 한 번 직접 바꿔 둔다: `sudo rm /etc/apt/sources.list.d/plexmediaserver.list` 후
    `curl -LsSf https://repo.plex.tv/scripts/setupRepo.sh | sudo bash` (묻고 답하는 스크립트라 봇이 대신 못 함). 도커 Plex는 대상이 아니다),
    그리고 **이 봇 자신**(etc의 봇 폴더 - `scripts/git_pull_deploy.sh`를 따로 띄워 받아서 스스로 다시 켠다. 시청·독서와 상관없어 재생 중이든
    몇 시든 하고, 로컬 수정이 있으면 하지 않는다. 10분 안에 다시 켜지지 않으면 ⚠️로 알림. 경로는 `PORING_UPDATE_DISCORD_BOT_DIR`). 새 버전을 처음 보면 받을지 정한다 -
    기본은 **규칙**(`PORING_UPDATE_JUDGE=rule`, LLM 없음): 변경 내용에 .env/설정 추가·마이그레이션·호환 깨짐·수동 작업 표시가 있으면 미루고 알림,
    없으면 받는다. `PORING_UPDATE_JUDGE=llm`이면 예전처럼 담당 인물 회의(LLM)가 정하고 이야기 한두 문장을 쓴다.
    **실패하면 되돌리기**: YM_PLAYER·짐꾼·3D 서재(git으로 까는 앱)는 업데이트가 실패하면 이전 커밋으로 되돌려(`git reset --hard` + pip + 다시 시작)
    다시 켜고, 그 버전은 더 새 버전이 오거나 손으로(`update_app`) 할 때까지 다시 시도하지 않는다 (북오아시스 update.sh·Plex apt·봇 자신은 알림만). 실행은 재생 없음 ·
    plex01 2단계 이하 · 로컬 수정 없음(북오아시스 제외 - update.sh가 처리) · 북오아시스는 04~08시일 때만. 끝나면 서비스/컨테이너가
    살아 있는지 확인하고 채널에 ✅/⚠️(되돌릴 커밋) + 거리 사건(관련 인물 바로 반응). 도구 `get_app_versions` / `update_app`(관리자).
    `.env`: `PORING_UPDATE_AUTO=0`(끔), `PORING_UPDATE_JUDGE`(rule/llm), `PORING_UPDATE_<KEY>_DIR`, `PORING_UPDATE_<KEY>_HOURS`(예: `4-8`, 빈 값 = 언제든).
  - 단계 변화와 조치는 💠 서버 조절 채널 한 줄 + 거리 사건(권지아·권태준·애순이가 바로 반응). 모니터링 사고 알림으로는 치지 않는다.
    장애 비상 위험도는 가장 높은 지수. `/포링푸드비상`에 지금 단계/지수/조치. 시험만 하려면 `PORING_LOADSHED_DRY=1`, 끄려면 `PORING_LOADSHED=0`.
- **바로 전파** (`agents.react_now`, 봇 `load_guard` 매분): 서버 조절이 컨테이너를 내리거나/늦추거나 되돌린 순간, 그리고 표에 있는
  컨테이너가 꺼지거나 켜진 것(사람이 직접 docker stop/start 한 것도 - 서버 조절이 매분 재는 `docker stats` 목록으로 `facilities.quick`이
  잡는다, 원래는 매시 회차에만 봤다)을 1) 채널에 바로 알리고(💠 서버 조절 / 🛰️ 모니터링 - 실제 서버/컨테이너 이름 + 이야기 한 줄,
  회차가 도는 중이어도 기다리지 않음), 2) 회차 잠금 안에서 바로 이어서 인물 세계에 반영한다 - 거리 사건으로 기록하고 범위 안 사람
  모두의 받은편지함에 조용히 넣고, 관련 인물(권지아, 권태준, 그 시설 기관 사람 2명) 중 깨어 있는 사람은 다음 회차를 기다리지 않고
  지금 반응한다(파급 라운드 - 연락/단톡방 글/계획 변경이 실시간 대화로 이어짐).
- **인물 초상화 아바타** (`poring_food/avatars.py`): 기본 DiceBear 낙서 그림 대신 인물 프로필에 맞춘 사실적인 판타지 초상화.
  봇이 15분마다 아직 없는 사람 한 명씩 - LLM이 프로필을 영어 외모 묘사로 바꾸고 AI Horde(`PORING_AVATAR_MODEL`, 기본 Realistic
  Vision, 없으면 기본 모델)로 그려 `storage/poring_food/avatars/`에 256x256으로 저장. 디스코드 웹훅은 공개 주소로만 아바타를 받으므로
  봇 웹 서버(`PORING_WEBHOOK_PORT`)가 `GET /avatars/<파일>`로 내보내고 바깥 주소를 `PORING_AVATAR_BASE_URL`에 넣는다(nginx proxy
  manager 등). 주소가 없으면 꺼짐(기존 아바타 그대로). 봇 계정 인물(애순이/소라)은 계정 사진. 다시 그리기:
  `python -m poring_food.avatars --force 이름`.
- **서버실 잔해 치우기/택배 우편함** (`poring_food/street_mail.py`): 메일 관리 Apps Script가 📣│알림방(`PORING_MAIL_CHANNEL_ID`)에 올리는
  웹훅 알림을 봇(아메하나)이 읽어 거리 일로 바꾼다. 스크립트는 `scripts/gas/mail_manage.gs` - `NOTICE_MODE="01"`은 기존처럼 알림방에
  사람이 보는 알림, `"02"`는 알림방엔 아무것도 안 올리고 봇만 보는 비공개 채널(`PORING_MAIL_HIDDEN_CHANNEL_ID`)에
  `poring-mail kind=… count=…` 한 줄만(제목/미리보기 없음) - 봇이 읽고 지운 뒤(`PORING_MAIL_DELETE=0`이면 남김) 아래 이야기로만 남긴다. "N개의 메일을 휴지통으로" → 민재현이 서버실 아래 몬스터 잔해
  N/5수레를 치우고 품삯(수레당 2천 원) + 사내 단톡방 🧹 한마디(30개 넘으면 "서버실 대청소" 거리 사건). 트래픽 소진 → 메신저 중계탑
  리소스 바닥, 서버 다운 → 이웃 거리 서버 붕괴 소식(거리 사건, 같은 종류는 3시간에 한 번), NAS 작업 완료 → 서경호에게 물류창고 정리 끝,
  Takeout → 출입구 택배 초소에 큰 짐, 인증 코드/새 메일 → 택배 우편함 봉인 편지/편지 수만. **메일 제목/미리보기/인증 코드는 이야기에
  안 넣는다**(첫 줄 종류만 본다).
- **모니터링과 초소** (`poring_food/facilities.py`): 매시 회차 시작 때 docker MCP(`docker_local`=시설관리팀 본부 쪽 서버실, `docker_bookoasis`=
  편집국·영상팀 쪽 서버실)의 `list_containers`로 컨테이너가 켜져 있는지만 본다(로그는 안 봄). 컨테이너 = 서버실의 모니터링/시설: litellm-proxy/db
  (시설관리팀 리소스 중계탑/기록 보관소), docker-warproxy(출입구 택배 초소), vaultwarden(거리 열쇠지기 탑), bookoasis/mariadb/redis(편집국 서가
  모니터링/장부 금고/대출대 모니터), tautulli(영상팀 관객 세는 모니터), flaskfarm(영상팀 이야기 배급소). 멈추면 "OO 불 꺼짐" 사건(그
  기관 사람들 또는 거리 전체, 다시 켜질 때까지 진행 중인 일), 다시 켜지면 "다시 불 켜짐", 재시작만 했으면 "잠깐 꺼짐", 한 구역 시설이
  전부 재시작되면 "서버 장애 흔적" 하나로. 처음 조회는 기준만, 조회 실패한 서버는 건너뛴다. 끄려면 `PORING_FACILITIES=0`.
- **뉴스 소문** (`poring_food/news.py`): 실제 한국 검색어/뉴스 제목을 "뉴스가 전한 업계 소문"으로 판단/세계 엔진에 넣는다
  (거리 사람들의 업계 소문·수다로 옮겨 말하라고 프롬프트에 적는다). 주식 시세는 "증권 시세(실제 주식 시세)", 봇 미니게임은 솥뚜껑 주점 구석의 내기 판.
- **세계 초기화** (`poring_food/reset_world.py`): 상태 폴더를 `storage/poring_food_archive_<날짜시각>/`에 그대로 백업하고
  이야기 기록(기억/연대기/관계/상태/실적/빌런/예약함)을 지운 뒤 1일차로 시작한다. 실제 데이터 캐시(뉴스/시세/날씨/실측 지표/
  북오아시스·Plex 본 목록)는 남긴다. 첫 주는 세계 엔진이 하루 계획 때 `worldcfg.SEEDS`(개업 떡, 물류창고 칸 나누기 거리 회의, 첫 심야
  심야 시사회 접속 폭주 불만, 첫 대량 입고, 관리비 인상, 첫 주 결산과 버틴 밤들)를 참고한다. 봇을 멈추고 실행:
  `sudo systemctl stop discord_bot_v2 && venv/bin/python -m poring_food.reset_world --yes && sudo systemctl start discord_bot_v2`
- 원래 별도 저장소(`yume-script/porning_food`)의 cron 스크립트였는데 봇으로 합쳤다. 코드는 `poring_food/`,
  기본 데이터(조직도/페르소나/경쟁사)는 `poring_food/data/`, 실행 중 쌓이는 상태(현재 상태/히스토리/
  인물 상태/관계/최근 이슈/서고 점검)는 `storage/poring_food/`.
- **실행**: `cogs/poring_food.py`가 매시 `PORING_FOOD_RUN_MINUTE`분(기본 3분, KST)에 한 회차를 돌린다.
  포링푸드 코드는 동기(requests) 코드라 스레드에서 돌려서 봇을 막지 않는다. 관리자는 `/포링푸드실행`으로
  지금 바로 한 회차를 돌려볼 수 있다. 봇이 꺼져 있던 시간의 회차는 건너뛴다.
- **LLM 두 단계 (`poring_food/llm.py`)**: 자주 부르는 것(매시 판단/대화 한마디/투표)은 기본 모델(`PORING_LLM_MODEL`),
  하루 몇 번뿐인 중요한 판단(모임 결론, 거리 프로젝트 계획, 연대기 하루/주/월 요약, 세계 엔진 하루 계획, 작가 회의,
  주간 실적 발표)은 상위 모델(`PORING_LLM_MODEL_SMART`, 기본 `gemini-free3_7`). 무료 키의 하루 한도가 작아서
  하루 `PORING_LLM_SMART_DAILY_MAX`(기본 15)회까지만 쓰고, 넘거나 실패하면 기본 모델로 바로 다시 부른다.
  기본 모델이 분당 한도(HTTP 429)에 걸리면 `PORING_LLM_RETRY_SEC`초 쉬고 한 번 더. 스토리(장면/작가 회의)도 같은 함수를 쓴다.
  인물 전용 모델(`PORING_AGENT_MODELS`, 기본 10명 `groq_free:소라,윤채아,문하늘,강태오,정하린,이나연,장만석,송다은,배수진,권태준`): 그 인물의 판단/대화/모임 발언/투표는 그 모델로
  (다른 두뇌라 말투와 판단이 확실히 달라지고, 기본 모델 하루 한도도 아낀다). `reasoning_effort=low`로 생각 토큰을 줄이고,
  실패하면 그 호출만 기본 모델로, 429면 1분간 기본 모델로.
  분당 토큰 예산(`PORING_AGENT_MODEL_TPM`, 기본 40000 = groq 키 5개 x 8,000): 최근 60초에 쓴 토큰 + 이번 호출 예상(프롬프트
  글자 수/1.6 + 응답 700)이 예산의 85%를 넘으면 자리가 날 때까지 최대 `PORING_AGENT_MODEL_WAIT_SEC`(15)초 기다리고, 그래도
  안 나면 그 호출만 기본 모델로 - 동시에 몰려 키 묶음 전체가 429를 내는 일을 막는다. 키를 늘리면 이 값만 올리면 된다.
  매시 판단은 동시에 돌린다 - 기본 모델 `PORING_AGENT_DECIDE_PARALLEL`(1)명, 인물 전용 모델 `PORING_AGENT_DECIDE_PARALLEL_OWN`(2)명씩
  따로(판단이 다 끝나야 대화가 시작되니 여기가 디스코드가 조용한 시간을 정한다). 회차 시작/끝은 **카톡방에만** 알린다
  ("🕒 HH:MM 포링푸드 회차 시작…" / "✅ HH:MM 포링푸드 회차 완료 (걸린 시간 · 판단 N명 · 올라갈 글 M개)", 실패면 ⚠️ -
  `PORING_TICK_NOTICE`, 0이면 끔). 디스코드 채널엔 대화만 올라간다.
  **이상 감지**(`poring_food/health.py`, `PORING_HEALTH_ALERT`): 회차가 끝날 때마다 훑어보고 문제가 이어지면 카톡방에 원인을
  짚어서 알린다 - 회차 실패(2회 연속), LiteLLM 연결 실패/5xx(2회), 기본 모델 429(2회), 인물 전용 모델 401/403(바로),
  판단 절반 넘게 실패(2회), 깨어 있는 시간에 대화가 하나도 안 생김(3회), 회차 45분 넘음. 같은 원인은 6시간에 한 번,
  풀리면 "✅ 회복" 한 번. 상위 모델 429는 원래 한도가 작아서 알리지 않는다.
- **반복 방지** (`poring_food/novelty.py`, LLM 호출 추가 없음): 대화/연재 장면/단톡방 글/세계 사건을 화제로 기록한다
  (world.db `topics`, 21일 보관, 의미 검색 모델이 있으면 벡터로, 없으면 글자 겹침으로 비교).
  - 대화 첫마디가 최근 14일 화제와 비슷하면(2번+) "이 얘기는 N번 했다 - 진전시키거나 다른 얘기로" 안내가 대화 프롬프트에 붙는다.
  - 판단/장면 프롬프트에 그 사람의 "요즘 지겹게 한 얘기"(14일 동안 3번+ 한 묶음)가 들어간다.
  - 세계 엔진: 사건마다 종류(연애/돈/사고/건강/가족/외부 손님/축제/날씨/경쟁사/취미/갈등/행운/동네 변화/인사/해프닝/추억)를
    붙이고, 최근 2주에 많이 나온 종류는 피하고 안 나온 종류를 2개 이상 넣게 한다. 실제 달력(공휴일/기념일/설날·추석/이달 분위기)도
    다가오면 알려 준다.
- **바깥 세상 뉴스** (`poring_food/news.py`, `PORING_NEWS`, LLM 호출 없음): Google 트렌드(한국 검색어 + 관련 기사)와 Google 뉴스
  (경제/IT/연예/스포츠/건강/과학 헤드라인 + 식품·콘텐츠·물류·광주 검색) RSS를 하루 3번(7/12/18시 이후 첫 회차) 받는다(키 없음).
  정치/선거/사건사고(사망·범죄·참사)/전쟁/혐오 단어가 든 제목은 거르고(`PORING_NEWS_BLOCK`으로 추가), 처음 본 지 2일 지난 제목은 뺀다.
  - 인물 판단: 소속/역할로 정한 관심 분야(책방=연예·콘텐츠·출판·경제·광주, 영상팀=연예·콘텐츠·영화·IT·경제, 동네=광주·연예·스포츠·건강,
    agents.json `"interests"`로 바꿀 수 있음) 소식 3개 + 검색어 하나 - "그 뉴스 봤어요?" 같은 얘깃거리.
  - 세계 엔진: 하루 계획 때 오늘 헤드라인 10개 - 실제 뉴스에 반응하는 거리 사건. 하루 중 뉴스가 새로 들어오면(새 제목 3개 이상)
    그 회차에 남은 시간 사건 0~2개를 더한다(LLM 1회, 이미 정한 사건은 그대로 - 지금 시각 사건은 바로 터진다). 바깥 세상 신호 "오늘 세상의 화제"도 실제
    검색어/헤드라인으로 (예전엔 LLM이 고른 화제 하나 - 뉴스를 못 받은 날만 그걸 쓴다).
- **인물들이 쓰는 봇 명령어** (`poring_food/hobbies.py`, `PORING_HOBBIES`) - 친 명령은 그 인물 이름으로, 결과는 봇으로 차례대로 올라간다:
  - `/주식` `/환율`: 매시 실제 시세(Yahoo 금융, 국내 10종목 + 애플/엔비디아/테슬라)와 환율(Frankfurter)을 받아 두고(키 없음),
    경제에 관심 있는 인물은 판단 때 시세/환율/내 보유 종목을 보고 `stock`(매수/매도)을 고른다(LLM 호출 추가 없음, 하루 1번).
    돈은 이야기 속 돈 - 매수는 가진 돈의 30%·`PORING_STOCK_MAX_BUY` 이하 정수 주, 매도는 전량. 결과는 "📈 증권 앱".
    평일 16시 이후 첫 회차에 오늘 평가손익으로 기분이 바뀌고, 30만 원 넘게 움직이면 기억 + 파급 반응 거리.
  - `/운세`: 아침에 인물들 띠(agents.json `"zodiac"` 또는 이름으로)의 오늘 운세를 네이버에서 받아(봇의 /운세와 같은 방식)
    판단에 넣고, 아침에 몇 명(하루 3명)은 /운세를 친 것처럼 올린다.
  - `/그림`: 화가 인물(`PORING_ARTISTS`, 구본우/주재인)이 그리고 싶을 때 `drawing`(제목/영어 프롬프트) → 봇의 이미지 생성 큐로
    실제 그림을 그 인물 이름으로 올린다(하루 `PORING_DRAW_PER_DAY`장, 한 사람 1장, 예약함 "draw" - 봇이 만들어 올림).
  - `/개미소리`: 가게 직원(책방/영상팀)이 속이 터질 때 `ant_voice` → 개미 말풍선 짤을 에이전트 채널에
    (하루 `PORING_ANT_PER_DAY`장, 한 사람 1장, 예약함 "ant").
- **빌런** (`poring_food/villains.py`, `PORING_VILLAINS`): agents.json에서 `"villain"`(숨은 목표 agenda / 수법 methods /
  노리는 사람 targets)이 있는 인물 - 백상만(실적 독식·말대꾸하는 부하 좌천), 장만석(애순이 팀 공 가로채고 과장 승진),
  안대풍(월세 인상·재개발로 버티는 세입자 내보내기). 교체되지 않는다(`"fixed"`).
  - 악역 연기 원칙: 판단/대화/모임 모두에 "착해지지 마라, 쉽게 사과/화해하지 마라, 겉으로 웃어도 속으로 계산" (LLM 호출 추가 없음).
  - 수작: `PORING_VILLAIN_EVERY_DAYS`(2)일에 한 번, 10시 이후 첫 회차에 하나 꾸민다(LLM 1회). 당한 사람은 사건(깨움), 같은
    회사/동네는 소문(누가 했는지 숨길 수 있다), 연대기 "진행 중인 일"로 남는다(사내 빌런의 수작은 그 회사 사람만 본다) -
    따지러 가거나 모임으로 맞서는 이야기로.
    숨긴 수작은 다음 날부터 하루 30% 확률로 들통나서 진실이 퍼지고 평판이 떨어진다. 빌런은 판단할 때 [나의 속셈]과 평판을 본다.
  - 수위는 드라마까지(갑질, 뒷담, 성과 가로채기, 월세 압박, 이간질) - 폭력/범죄/혐오/실존 인물 금지.
- **자리 인수인계** (`poring_food/handover.py`): 고정 인물(계정/역할/`"fixed"` - 애순이·소라·통장·빌런)을 뺀 사람은 매일 교체되는데,
  예전엔 실적 자리만 넘어가고 전임자가 하던 일/약속/다툼/받은 소식은 묻혔다. 이제 교체될 때 자리(소속+부서+직급) 기준으로:
  전임자의 중요한 기억·읽지 않은 소식·걸린 진행 중인 일·담당 실적으로 LLM이 인수인계서(이어갈 일 3~6줄, 사생활 제외)를 쓰고
  (교체 한 번에 1회) 후임이 7일 동안 판단 때 본다(영구 기억). 전임 앞으로 와 있던 소식은 후임에게, 같은 소속 동료에겐
  "OO 자리는 이제 XX 담당" 알림과 [요즘 바뀐 사람], 진행 중인 일엔 "XX가 이어받음". 빌런이 노리던 사람이 쉬러 가면 후임을 노린다.
- **봇 오락실** (`poring_food/arcade.py`, `PORING_ARCADE`): 인물이 매시 판단에서 개인시간에 하고 싶으면 봇 미니게임
  (가위바위보/주사위/슬롯머신/용호/다이스포커/블랙잭/바카라)을 고른다(`game` - LLM 호출 추가 없음). 판정/배당/일일 제한은 사람과
  똑같이 `core/game_engine.py`로 - 방은 `PORING_ARCADE_ROOM`(사람 머니와 섞이지 않음), 돈은 이야기 속 돈(하기 전에 게임 머니를
  맞추고 끝나면 바뀐 만큼 반영). 한 판 최대 `PORING_ARCADE_MAX_BET`(10만 원)·가진 돈의 10%, 한 사람 하루 `PORING_ARCADE_MAX_PER_DAY`(3)판.
  인물이 친 명령(`/블랙잭 50000`)과 "🎰 봇 오락실" 결과가 에이전트 채널에 차례로 올라가고, 따면 기분/자신감, 잃으면 스트레스,
  20만 원 넘게 오가면 기억에 남고 그 시간 파급 반응 거리가 된다(자랑하거나 하소연하러 연락).
  내기 판은 솥뚜껑 주점(`PORING_ARCADE_PLACE`) 구석에 있고 주인은 **주재인**(`PORING_ARCADE_MANAGER`): 손님이 한 판 할 때마다 주인이 자기 말투로
  한마디(LLM 1회/판, 주인이 자는 중이거나 본인이 하면 생략), 너무 잃는 손님은 오늘 그만 받고(cut_off), 20만 원 넘게 딴 손님이
  나오면 동네 단톡방에 알린다. 손님들이 잃은 돈 - 딴 돈 = 가게 매출 = 실적 자리 "오락기 매출"(점수 100 + 매출/5천 원, 손님 없으면 80).
- **인생 전환점** (`poring_food/milestones.py`, `PORING_MILESTONES`): 매일 10시 이후 첫 회차에 몇 명(기본: 한 사람당 한 달
  1.5번꼴, 같은 사람은 14일 간격)에게 삶의 큰 변화를 일으킨다(LLM 1회/명) - 성격·처지·목표·기억·지난 전환점에 맞게, 지난번과
  다른 종류로. 감정 변화 + 목표 갱신(이룬 목표는 빼고 새 목표) + 영구 기억 + 연대기. 당사자는 깨워서 그 시간에 반응하고, 공개되는
  일이면 같은 회사에 사건으로 퍼진다. 직급/소속 같은 조직 정보는 바꾸지 않는다(제안/심사/소문 단계까지만). 로그에 `[에이전트] 판단 N명 (초)`.
- **시간 안의 파급 라운드**: 처음 판단 → 대화/단톡방이 끝나면, 그 시간에 대화한 두 사람·소문을 들은 사람·단톡방에서
  이름이 불린 사람·그 글을 본 멤버 몇 명(무작위 3명)이 "방금 일어난 일"을 보고 **반응할지 말지 스스로 따져 본다**
  (LLM 1회: 고민 한 줄 + 이 일이 나에게 얼리소스 중요한지 1~10 → 가만히/연락/단톡방/계획 변경). 중요도를 3 미만으로 매기면
  행동하겠다고 해도 가만히로 본다. 연락하면 새 대화, 글을 쓰면 불린 사람과 본 사람이 다음 바퀴의 반응 거리가 된다 -
  "다툼 → 하소연 → 단톡방 → 사과"가 한 시간 안에 번진다. 연쇄 깊이 `PORING_RIPPLE_ROUNDS`(3)바퀴(HH:20/35/50로 표시),
  한 사람 한 시간 반응 `PORING_RIPPLE_PER_PERSON`(5)번(한 바퀴엔 서로 다른 일 2개까지 - 같은 일은 묶어서 한 번),
  반응으로 생기는 대화 `PORING_RIPPLE_CONVOS_PER_HOUR`(5)개, 한 사람 한 시간 대화 3개, 전체 반응 고민 `PORING_RIPPLE_MAX_REACTIONS`(20)번.
  로그: `반응 이름: 가만히 (중요도 2) - 고민: …`, `파급 라운드: 반응 고민 N번, 행동 M번, 새 대화 K개`.
- **차례대로 올리기 (예약함, `poring_food/outbox.py`)**: 회차는 몇 분 안에 그 시간의 대화를 다 만들지만, 올리는 건 이야기 속
  시각대로 한다 - 처음 대화는 HH:05~17 사이에 시작, 파급 반응은 HH:20/35/50 무렵, 다음 마디는 말 길이만큼 20~90초
  (메신저 40~180초) 뒤, 단톡방 글도 그 시간 안 어딘가, "지금 동네는"은 HH:56쯤. 다른 곳 대화는 각자 시간표대로라 중간에 섞인다.
  연재 장면(배경 인물)도 디스코드/카톡에 대사 하나씩(`PORING_KAKAO_PER_LINE`). 장면은 에이전트 대화 채널에
  화자 이름/아바타로 한 줄씩 올라가고(`-# 🎬 장소 · 시각 · 화자`) 방송 채널엔 안 간다(`PORING_SCENE_AGENT_CHANNEL=0`이면 예전처럼 방송 채널에). 봇이 5초마다 때가 된 글을 꺼내 보내고
  (`cogs/poring_food.py` drain_outbox), 봇이 꺼졌다 켜지면 90분 넘게 늦은 글은 버린다. 모임/투표는 그 자리에서 진행되는
  일이라 지금처럼 바로 올린다. `PORING_PACED=0`이면 예전처럼 만드는 즉시.
- **준실시간 대화** (`poring_food/live.py`, `PORING_LIVE`): 예전엔 03분 회차가 한 시간치 대화를 "지금 15:03" 기준으로 미리 다 만들어서,
  15:35에 올라온 대화가 "15시에 회의하자"고 하거나 같은 시간의 다른 대화/소식을 몰라 문맥이 어긋났다. 이제 회차는 판단(누가 언제
  누구에게 연락할지)까지만 하고 대화는 작업으로 넣는다. 봇의 `live_runner`가 20초마다 시각이 된 대화 하나를 **그 순간의 시각/상태/
  받은편지함으로** 만들어 바로 올리고, 대화가 끝나면 그 자리에서 파급 반응을 고민한다(반응 대화는 몇 분 뒤 작업으로 이어 붙임,
  시간당 상한은 회차와 같이 셈). 회차/모임/실시간 대화는 같은 잠금으로 하나씩만 돈다. 40분 넘게 늦은 작업(봇이 꺼져 있던 동안)은 버린다.
  모임 제안이 이미 지난 시각이면 다음 시간으로 잡는다.
- **동네 지도 그림 (`poring_food/townmap.py`)**: 매시 HH:56쯤 "지금 동네는"을 PNG 한 장으로 - 장소별 구역에 사람 이름(소속별 색 점,
  에이전트는 밝게/배경 인물은 흐리게, `*`는 이번 시간 새로 판단), 한두 명뿐인 곳은 "그 밖의 곳"에 "이름(장소)"로, 이번 시간
  대화한 사람끼리 선(직접 실선/메신저 점선), 아래에 이번 시간 대화 목록·속마음·거리 프로젝트 진행률·모임 제안. LLM 없음.
  글꼴은 개미 짤과 같은 `storage/assets/NanumGothicCoding.ttf`(없으면 원본 저장소에서 한 번 받음, `PORING_MAP_FONT`로 변경).
  그림을 못 만들면 예전 글 버전으로. `PORING_TOWN_MAP=0`이면 글만, `PORING_TOWN_VIEW_TEXT=1`이면 그림+글. 최근 72장은
  `storage/poring_food/townmap/`에 남는다.
- **기억 의미 검색 (`poring_food/semantic.py`)**: 에이전트가 판단할 때 "지금 상황(새 소식 + 평소 이 시간 루틴)"과 뜻이
  비슷한 기억을 로컬 임베딩(`jhgan/ko-sroberta-multitask`, 라그M 검색과 같은 모델 - API 한도/요금 없음)으로 찾는다.
  단어가 안 겹쳐도("야근" ↔ "밤 11시까지 남아서 보고서") 떠올린다. 판단 중에는 지금 상황 한 줄만 임베딩하고, 벡터가
  없는 기억은 백그라운드 스레드가 8개씩 쉬어 가며 채워 `world.db` `memory_vecs`에 저장한다(CPU 스레드 `PORING_EMBEDDING_THREADS`,
  기본 1 - 회차가 늘어지지 않게). sentence-transformers가 없거나 `PORING_MEMORY_SEMANTIC=0`이면 키워드만.
- **봇 것을 그대로 쓰는 것**: LLM(`LITELLM_*`, 모델만 `PORING_LLM_MODEL`로 따로 지정 가능), 카톡 브릿지
  (`KATALK_BRIDGE_URL`, 방은 `PORING_KAKAO_ROOM_ID`), 디스코드(`PORING_DISCORD_CHANNEL_ID`면 봇이 직접
  올림, 없으면 `PORING_DISCORD_WEBHOOK_URL` 웹훅), 북오아시스 MCP 연결, 대화 로그 DB("주문·고객 문의"/경쟁사 지표).
- **대화 중 조회**: `poring_food/tools.py`의 도구(`get_current_status`, `get_recent_history`,
  `get_all_characters_status`, `get_character_story`, `get_bookoasis_report` 등)를 아메하나/애순이가 바로
  쓴다 - 예전처럼 MCP 하위 프로세스를 띄우지 않는다.
- **애순이 겸직 - 사내 자료실 "북오아시스"**: 애순이가 방송 주인공인 시간에 봇의 bookoasis MCP로 신간/장서를
  **읽기 전용** 조회(`search_books`, `get_library_stats`만)해서, 신간 입고나 서고 연결 끊김/복구가 있을 때만
  이야기에 1~2문장 넣는다. 이야기는 카톡으로도 나가므로 기본값으로 adult 서재는 제목·통계 모두 뺀다
  (`BOOKOASIS_STORY_DB_TYPES`).
- 확률/가중치 조정값(`AESUN_SPOTLIGHT_WEIGHT`, `INTERACTION_HOURS`, `EXTERNAL_TOPIC_PROBABILITY` 등)은
  예전 이름 그대로 봇 `.env`에 둔다.
- **연재 드라마** (`poring_food/story.py`, `signals.py`): 인물들이 실제로 대화하고 그 대화가 쌓여 줄거리가 된다.
  - **장면**: `PORING_SCENE_HOURS`(기본 9,11,13,15,17,20시)마다 2~3명이 대사 4~8줄짜리 장면을 만들어
    디스코드/카톡에 올린다. 출연진은 진행 중인 줄거리의 등장인물에서 고르고(80%), 가끔은 우연한 일상 장면.
    대사 화자가 출연진이 아니면 그 장면은 버린다.
  - **기억**: 대화 원문(`dialogues.jsonl`), 두 사람 사이의 최근 사건 10개+친밀도(`relationships.json`),
    줄거리 2~4개와 "지난 이야기" 압축 요약(`story_arcs.json`) - 모두 `storage/poring_food/`.
  - **작가 회의**: 하루 한 번(`PORING_WRITERS_ROOM_HOUR`, 기본 23시) 그날 장면과 **바깥 세상 변화**를 보고
    줄거리를 진행/종결/새로 띄운다. 바깥 변화 = 광주 날씨, 오늘의 화제(뉴스/스포츠/영화), 카톡 브릿지 상태
    (공장 라인), 서버 상태(공장 설비), 생산/판매/주문 지표, 북오아시스 신간/장애(자료실), Redroid 차단(사내 보안),
    요일·월말·계절. 매 장면에도 같은 신호가 들어가서 인물들이 그날 실제 변화에 반응한다.
  - **MCP 실측 신호** (`poring_food/mcp_signals.py`): 매시 회차 시작 때 봇이 연결해 둔 MCP 서버로 한 번 조회한다.
    `korea_weather`(기상청 초단기예보, 광주 좌표) → 날씨 - 받으면 일지의 LLM 날씨 검색을 건너뛴다.
    `server_status` → 공장 설비(서버 전체 값 - 머신 전체 CPU=가동률, 메모리=작업장 혼잡도, 로컬 디스크 전체 합계=창고 적재율
    (`STATUS_TOTAL_FSTYPES`, 네트워크/클라우드 마운트 제외), 온도=설비 온도,
    가동시간=연속 가동, 멈춘 서비스=멈춘 라인). 평소엔 수치 한 줄, 임계값(폭염/폭우/과부하/창고 80·90%/
    과열/재부팅 등)을 넘을 때만 "사건"으로 표시한다. 실패한 서버는 그냥 빠진다.
  - **생산/판매/주문 지표** (`poring_food/metrics.py`, 매시 회차 시작 때 집계 → `storage/poring_food/metrics.json`):
    생산량 = 오늘 Plex 신규 등록 + 북오아시스 신규 권 수(이야기용 서재의 전체 권 수 - 어제 마지막 값), 판매량 = 오늘 Plex 재생 수(Tautulli,
    지금 시청 중인 수는 "매장 손님"), 주문·고객 문의 = 오늘 사람이 봇에게 보낸 메시지 수. 목표는 고정값이
    아니라 각 지표의 최근 7일 하루 평균이고, 지금 시각까지로 비례 환산해서 바쁨/평소/한산을 정한다.
    이야기에는 개수만 들어간다(제목 없음). 조회 실패 시 같은 날의 직전 값을 쓴다.
  - **매시 일지**에도 진행 중인 줄거리와 그 인물이 오늘 겪은 장면을 넣는다.
  - 대화 중 "포링푸드 요즘 무슨 일 있어?"는 `get_poring_story` 도구로 답한다.
  - 끄려면 `PORING_STORY_ENABLED=0` (예전 "우연한 마주침" 요약 방식으로 돌아감).
- **인물 상태와 기억** (`poring_food/life.py`, `memory.py`): 페르소나만이 아니라 "상태"가 있어서 사건이 다음 행동으로 이어진다.
  - 상태(`life_state.json`): 감정 6축(행복/스트레스/외로움/분노/설렘/자신감), 체력, 직무 만족, 돈, 목표.
    매시 규칙으로 바뀐다(근무·휴식·수면, 기준값으로 서서히 회복, 25일 월급·1일 월세·식비·여가비, 잔고 부족 스트레스,
    월말 마감/금요일/비/설비 이상 같은 바깥 신호). 같은 시간에 두 번 돌아도 한 번만 반영.
  - 사건 반영: 일지/장면 LLM이 JSON으로 같이 돌려준 `state_change`/`state_changes`를 한 번에 ±0.2까지만 반영
    (추가 LLM 호출 없음). 돈은 LLM이 못 바꾼다(규칙으로만).
  - 행동 연결: 개인 시간 일정의 가중치를 상태로 조정한다 (스트레스↑ → 솥뚜껑 주점, 체력↓ → 집 휴식, 외로움↑ → 친구/카페,
    설렘↑ → 데이트, 돈 부족 → 쇼핑/맛집↓). 애순이 일정에도 같은 규칙.
  - 기억(`memories.jsonl`): 경험을 한 줄 기억(중요도 1~10)으로 압축해 인물별로 쌓고, 최근성+중요도+지금 상황 관련성으로
    골라 일지/장면 프롬프트에 넣는다. 파일이 커지면 인물별 최근 150개 + 중요한 기억(60일)만 남긴다.
  - 조회 도구(`get_current_status`)에도 "지금 컨디션"이 같이 나온다.
- **LLM 에이전트 (3단계)** (`poring_food/agents.py`, `world.py`, `data/agents.json`): 스스로 판단하며 사는 인물.
  1번 애순이, 2번 소라(포링푸드 1층 카페 '오후세시' 사장, 새 인물) - 각자 디스코드 봇 계정.
  + 봇 토큰 없는 에이전트(웹훅): 포링푸드/에린 로지스틱스 사람들, 애순이·소라의 사람들(김선영/차건우/강단이,
  `data/aesun_circle_organization.json`), 거리 주민(`data/gwangju_dongne_organization.json`).
  + 인물 (2026-11 출판사 이야기부터 모두 요즘 한국 이름, 회사 사람은 12명):
    편집국 7명 - 애순이(대표 겸 편집장)/정하린(입고·제작)/강태오(제작·물류)/윤채아(성인 서고 편집자)/송다은(독자센터)/최준혁(북큐레이터)/장만석(북스타 감사역).
    영상콘텐츠팀 5명 - 배수진(팀장)/이나연(영상 PD)/문하늘(홍보)/백상만(투자사 감독관)/소라(1층 카페 오후세시 사장).
    오아시스 거리 - 권태준(시설관리팀장)/권지아(서버 관리자)/서경호(보안)/고민수(민원)/유리나(관리비 정산)/구영철(상가번영회장)/
    안대풍(건물주)/서다인(건물 관리 대리인)/탁기범(경비원)/민재현(해결사 프리랜서)/하수아(약사)/류하은(간호사)/연서해(번역가)/
    선기철(솥뚜껑 주점)/류지오(주방 보조)/김기진(수리 공방)/나미란(중고 장비)/구본우(간판·벽화)/이주미(일러스트레이터)/계도훈(건설 인부)/
    주재인(보드게임 카페)/백형도(검도관 관장)/이루나(구인구직 센터) + 이웃 서시온/하윤아/문다솔/신세리/민준기.
    주변 사람들 - 김선영(엄마)/차건우(게임 길드 '포링사랑' 길드장)/강단이(출판사 '겨루' 편집자).
  채널 웹훅 하나로 이름/아바타를 바꿔 말한다(웹훅은 `PORING_AGENT_WEBHOOK_URL` 또는 카제 봇 `KAJE_BOT_TOKEN`/아메하나가
  채널 "웹후크 관리" 권한으로 찾거나 만듦, 안 되면 아메하나가 "**이름**: …"으로 대신).
  토큰 없는 에이전트는 `decide_every`(기본 3)시간마다 판단하고, 사건/메시지를 받으면 바로 깨어난다(그 사이엔 최근 판단을 이어감).
  최대 `PORING_AGENT_MAX`명(기본 50).
  - **에이전트 5명** (`PORING_ROLE_ONLY=1`일 때 `PORING_ROLE_AGENTS`, 기본 5, 0이면 담당자 12명 모두): 시스템 담당자 중 중요한 시스템
    순서(`stewards.PRIORITY`)로 애순이(조정)·소라(Plex·Tautulli)·권지아(서버 조절·LiteLLM·vaultwarden·warproxy·ClamAV)·
    정하린(북오아시스·원고 운반 봇·업로드)·이나연(flaskfarm·YM_PLAYER)만 LLM 에이전트로 말하고 판단한다. 빠진 담당자의 시설은
    `stewards.BACKUP`을 따라 남은 사람이 넘겨받아 프롬프트·서버 관리 대화·부하 대책 회의에 그대로 나온다.
    인물 대화(이야기)를 다시 켜려면 `poring.env`(또는 `.env`)에서 `PORING_FOOD_ENABLED=1`.
  - 지금 구성(38명): ZEEPS 편집국 7, ZEEPS 영상콘텐츠팀 5(소라 포함), 오아시스 거리 23(시설관리팀 5 + 거리 주민 18), 애순이·소라의 사람들 3.
    판단 주기: 애순이/소라 매시간, 2시간/3시간 (소식을 받으면 바로). 회사 사람은 12명으로 줄였고(2026-11) `reserve`는 비어 있다 - 교체는 거리 배경 인물 중에서만.
  - 교체(`poring_food/rotation.py`): 하루 한 번(5시 이후 첫 회차) 책방/영상팀/거리마다 가장 오래 에이전트였던 사람 1명이
    배경 인물로 쉬고, 가장 오래 쉰 배경 인물 1명이 에이전트로 나선다(소속별 인원 유지, "동네 소식"으로 채널에 알림, 연대기 기록).
    고정: 디스코드 계정/역할(통장)/`"fixed": true`, 지금 맡은 프로젝트 담당자와 모임 제안자(담당 업무는 자리에 붙어서 인수인계됨). 처음 나서는 배경 인물은
    LLM이 조직도 설정으로 프로필을 한 번 써 두고(agents.json `reserve`에 손으로 쓴 프로필이 있으면 그것), 기억/관계는 이름으로
    이어진다. `PORING_AGENT_ROTATION=0`이면 끔, `PORING_AGENT_ROTATION_SWAPS`로 소속별 교체 인원.
  - 새 이웃(`poring_food/newcomers.py`): 주 1회(월요일 6시 이후 첫 회차) `data/drama_pool.json`에서 아직 안 쓴 판타지 애니메이션을
    골라(다 쓰면 LLM이 직접) 그 인물 3~5명이 작품 속 성향대로 동네 배경 인물로 이사 온다(실존 인물과 같은 이름/이미 있는 이름 제외).
    채널 "🚚 새 이웃" 공지, 연대기 기록, 모두에게 소식(깨우지 않음). 하루 교체 때 동네 에이전트로 나설 수 있다.
    동네 배경 인물이 `PORING_MAX_TOWN_NPC`(기본 60)를 넘으면 먼저 온 새 이웃(지금 에이전트가 아닌)부터 이사 간다(조직도의
    원래 주민은 안 감, 기록은 남음). `/포링푸드이웃 [작품]`로 바로 이사 오게 할 수 있다. `PORING_NEWCOMERS=0`이면 끔.
  - 매시: 지각(시각/날씨/바깥 신호, 평소 루틴, 자기 상태와 기억, 받은편지함의 사건/소문/메시지, 애순이는 지난 회차 이후
    카톡 대화) → 판단(어디서 무엇을, 속마음, 계획, 마음 변화, 기억, 연락) → 필요하면 다른 에이전트와 대화.
  - 대화: 두 에이전트가 한 턴씩, 턴마다 말하는 사람의 LLM이 자기 상태/기억만 보고 말한다(상대 속마음은 모름).
    각자 자기 디스코드 계정(애순이/소라 봇)으로 `PORING_AGENT_CHANNEL_ID`(기본 포링푸드 방송 채널)에 올린다.
    한 시간에 `PORING_AGENT_CONVOS_PER_HOUR`(기본 3)개까지 동시에(한 사람은 한 시간에 한 대화), 하루 최대 `PORING_AGENT_MAX_CONVOS_PER_DAY`(기본 48)번 (처음 판단에서 나온 대화만 센다 - 파급 반응 대화는 시간당 상한만). 상대가 자는 시간이면 메시지만 남기고, 깨어나면 읽는다.
  - 세계 엔진: 그날 처음(6시 이후) LLM이 사건 3~6개를 시각별로 계획해 두고 에이전트에게는 숨긴다. 시각이 되면 당사자에게만
    전달(회사 내부의 불확실한 일은 먼저 소문, 2시간 뒤 사실로). 회사/동네 사건은 그곳 배경 인물 상태에도 반영되고
    "오늘 회사/동네에서 생긴 일"로 장면/일지에 들어간다(에이전트 개인 사건은 당사자만 앎).
  - 작가 회의 줄거리와 작가가 쓰는 장면에는 에이전트를 넣지 않는다(에이전트는 미래를 모르고, 스스로 말한다).
    에이전트가 일지 주인공이면 줄거리 대신 "이번 시간 실제로 한 일과 생각"으로 쓴다.
  - 엿듣기/소문: 대화가 끝나면 같은 곳에 있던 사람(직접 만난 대화)이나 같은 회사 동료에게 확률적으로
    "누구랑 누가 이런 얘기를 하더라"가 받은편지함 소문으로 전해진다(최대 2명, 메신저 대화는 잘 안 새고 중요한 얘기일수록
    잘 퍼짐). 받은 사람은 그 소식으로 깨어나 판단하고, 또 다른 사람에게 옮길 수 있다. 추가 LLM 호출 없음.
  - 가게 단톡방(📚 책방 단톡방 / 🎬 영상팀 단톡방, 채널은 에이전트 대화 채널 하나): 그 가게 소속 에이전트는 판단할 때
    단톡방 최근 글(`group_chat.jsonl`)을 보고, 공지/질문/잡담/답이 있으면 `group_post`로 올린다(시간당 2개, 하루
    `PORING_GROUP_MAX_POSTS_PER_DAY`개). 모두가 보는 곳이라 비밀/험담은 안 쓰게 하고, 이름이 불린 동료는 바로 깨어난다.
    토큰 없는 인물은 그 채널 웹훅으로(`PORING_AGENT_WEBHOOK_URL` 또는 자동 생성).
  - 동네 단톡방: `agents.json`의 `"groups": ["동네 단톡방"]` 인물(애순이/소라/정하린/유리나 + 거리 주민 18명)이
    같은 방식으로 올린다. 채널은 `PORING_TOWN_CHAT_CHANNEL_ID`, 비우면 에이전트 대화 채널에 "🏘️ 동네 단톡방" 머리말을 붙여서.
    `group_post`는 `{"group": "...", "text": "..."}`로 어느 방에 쓸지 고른다(방마다 하루 상한 따로).
  - 단골 가게 소문: `"hangouts"`(카페 오후세시/솥뚜껑 주점/헬스장/편의점)가 겹치는 사람에게도 대화가
    "○○에서 들었는데…"로 전해진다(회사가 달라도 단골끼리 말이 돎).
  - Plex 상영 알림(`poring_food/plex_watch.py`): 봇이 1분마다 Tautulli `get_activity`(HTTP API, `TAUTULLI_URL` +
    `TAUTULLI_API_KEY`)를 보고, 새로 재생이 시작되면 "카페 오후세시 스크린에 손님이 영상을 틀었다"는 설정으로 소라
    (`PORING_PLEX_WATCH_ANNOUNCER`)가 자기 말투로 동네 단톡방에 📺 한마디를 올린다(LLM 1회, 실패하면 정해진 문장).
    실제 시청자 계정 이름은 넣지 않고, 성인 등급이나 `PORING_PLEX_WATCH_HIDE_LIBRARIES` 라이브러리 영상은 제목 없이.
    일시정지→재개는 새로 치지 않고, 같은 작품(시리즈 단위)은 3시간 안에 다시 안 알리며, 한 시간 3개까지, 소라가 자는
    시간엔 기록만. 인물들은 판단 때 최근 3시간 동안 튼 영상을 얘깃거리로 본다. 끄려면 `PORING_PLEX_WATCH=0`.
  - 정보 칸막이: 회사 안의 일(실적/인사/수치/사내 다툼/사내 소문)은 그 회사 사람만 안다. 연대기 "진행 중인 일"에 범위
    (`scope`: 빈칸=동네 공개, 회사 이름=그 회사 안)가 붙고, 하루 요약도 동네 공개본(`public`)과 회사별 사내본(`company`)을
    따로 쓴다. 판단/모임 지각은 동네 일 + 우리 회사 일만 보고(세계 엔진은 전부), 같은 회사 두 사람의 사무실/메신저 대화는
    그 회사 동료에게만 샌다. 연기 원칙에 "[아는 것의 한계] 다른 회사 안의 일은 직접 겪거나 들은 것만 안다 - 아는 척하거나
    그걸로 따지지 마라"가 들어간다. 범위 없이 남아 있던 예전 기록은 회사 이름이나 한 회사 사람만 나오면 그 회사 일로 본다.
  - 배경 인물 일정(`characters.life_type`/`get_generic_schedule`): 조직도 직책/부서/설정/회사로 나이대·직업 유형을 짐작해
    그에 맞게 산다 - 초등학생(등교-학교-학원/놀이터, 21시 취침), 고등학생/대학생/수험생(학교·독서실), 할머니(새벽 산책-경로당/
    시장/TV, 21시 취침), 가게 주인(솥뚜껑 주점/솥뚜껑 주점 17~02시, 시장 새벽~저녁, 이발소 10~20시…), 의사/치위생사, 간호사/순경(주간/
    야간/비번 교대), 동장/통장, 프리랜서(작가/PD/변호사/정비공…), 회사원. 아침엔 출근/등교 준비(주말엔 늦잠), 밤늦게는 대부분 집.
  - 지금 동네는(`PORING_AGENT_STATUS_DIGEST`, 기본 켬): 매시 배경 인물 상태를 갱신한 뒤 에이전트+배경 인물 전원이 어디서 뭘
    하는지 장소별로(카페 오후세시/솥뚜껑 주점/헬스장/편의점/포링푸드/집…, 자는 사람은 숫자만) "동네 소식"으로 대화 채널에 올린다.
    에이전트는 굵게, 이번 시간 새로 판단한 사람은 🆕, 그중 몇 명은 💭 속마음 한 줄.
  - 담당 실적(`poring_food/kpi.py`): 봇이 쓰는 MCP의 실제 수치가 "자리(부서 업무)"의 실적이다. 사람이 아니라 자리에 붙어서,
    담당자가 교체로 쉬러 가면 같은 소속·부서 에이전트가 인수인계받는다(받은편지함/기억/연대기, 부서에 아무도 없으면 공석).
    | 자리 | 부서 | 실제 수치 | 처음 담당 |
    |---|---|---|---|
    | 책 입고 | ZEEPS 편집국 운영 | 북오아시스 `BOOKOASIS_STORY_DB_TYPES` 오늘 입고 권 수 | 애순이 |
    | 성인 서고 입고 | ZEEPS 편집국 성인 서고 | `BOOKOASIS_ADULT_DB_TYPES` 오늘 입고 권 수(개수만) | 윤채아 |
    | 대출 문의 처리 | ZEEPS 편집국 독자센터 | 가상 손님 문의 처리율 + 실제 봇 대화(VIP 문의) 가산 | 송다은 |
    | 새 영상 입고 | ZEEPS 영상콘텐츠팀 영상 제작팀 | Plex 오늘 신규 영상 수 | 이나연 |
    | 시청(매표) | ZEEPS 영상콘텐츠팀 시사회·홍보 | Tautulli 오늘 재생 수 | 문하늘 |
    | 지금 관객 | ZEEPS 영상콘텐츠팀 카페 오후세시 | Tautulli 지금 시청 중인 스트림 수 | 소라 |
    | 서버 부하 | 오아시스 거리 시설관리팀 | server_status 서버(머신) 전체 CPU % (80% 넘으면 과부하 감점) | 권지아 |
    | 물류창고 적재율 | 오아시스 거리 시설관리팀 | server_status 로컬 디스크 전체 % (낮을수록 좋음) | 서경호 |
    | 서버실 안정 | 오아시스 거리 시설관리팀 | 연속 가동일/멈춘 서비스 수 | 권태준 |
    | 시설관리팀 주문 처리 | 오아시스 거리 시설관리팀 | LiteLLM 오늘 요청 수 (프록시 전체, 못 받으면 봇 집계 / 실패가 많으면 경고) | 고민수 |
    | 리소스 소모 | 오아시스 거리 시설관리팀 | LiteLLM 오늘 토큰 (평소보다 적을수록 좋음) | 유리나 |
    | 주점 내기 판 매출 | 오아시스 거리 (거리 가게) | 솥뚜껑 주점 내기 판 - 손님(인물)들이 잃은 돈 - 딴 돈 | 주재인 |
    - 판단할 때 "내 담당 업무" 수치와 이번 주 내 점수를 본다. 누적 지표가 늘면 받은편지함에 알림(깨우지 않음), 평소 하루 평균의
      2배 이상(최소 10건)이면 "○○ 폭주" 회사 사건(하루 한 번), 18시 이후에도 한산하면 담당자에게만. 수준 지표는 이상(과부하/
      창고 85%+/멈춘 라인/재가동)이 생긴 날 한 번 담당자를 깨운다.
    - 점수: 매시 자리별 오늘 점수(평소=100, 최대 200)를 그날 담당자 이름과 함께 `kpi.json`에 남긴다.
    - 주간 실적 발표: 월요일 9시 이후 첫 회차, 지난주 점수로 소속별 순위. 책방/영상팀은 사장(없으면 운영 부장)이 그 가게 단톡방에 발표
      (LLM 1회), 1등은 기분/자신감 + 보너스 `PORING_KPI_WEEKLY_BONUS`(기본 30만 원), 꼴찌는 스트레스. 혼자인 소속은 본인에게만 알림.
    - 월간 평가: 매달 1일 9시 이후, 지난달 소속별 1등에게 "N월 우수 사원" 칭호 + 상여 `PORING_KPI_MONTHLY_BONUS` - 영구 기억.
    - 고객 문의 창구(송다은 자리): 봇에게 말 거는 사람이 적은 서버라 메시지 수 대신 **가상 손님 문의**를 쓴다. 하루 수요 =
      `PORING_DESK_DAILY`(60) x 요일(월 1.3 ~ 일 0.5) x 날씨(비/눈/폭염/한파면 배송 문의 증가) x 그날 운(0.75~1.3, 날짜로 고정).
      매시 지난 한 시간치 문의가 시간대 비율(업무 시간에 몰림)로 들어오고, 담당자가 그 시간에 한 일만큼 처리한다(일하는 중
      시간당 약 10건 x 체력/스트레스, 이동 중 3, 개인시간 2, 자는 중 0, 공석 0). 못 한 건 대기로 다음 시간/다음 날로 넘어가고,
      대기 25건 이상이면 담당자에게 경고. 실제 사람이 봇에게 보낸 메시지는 **VIP 문의**(바로 응대한 것으로 침) - 1건을 일반
      문의 `PORING_DESK_VIP_WEIGHT`(3)건 실적으로 가산하고 담당자 받은편지함에 알린다. 점수 = (처리 + VIP x 가중치) / 들어온 문의 x 100.
    - 날씨 장사: agents.json `"trade"`(소라=카페(카페), 김기진=솥뚜껑 주점)는 기상청 날씨로 오늘 손님 증감(비/눈/폭염/한파)을 본다.
  - 관리자 개입: 예전의 `/포링푸드사건`/`/포링푸드메시지`는 매시 회차와 겹치면 넣은 소식이 사라질 수 있어서 내렸다
    (`agents.inject_event`/`send_message` 함수는 다음 아이디어를 위해 남겨 둠).
  - 모임(`/포링푸드모임 주제 [참가자] [장소] [발언수]`): 여러 에이전트가 한자리에 모여 돌아가며 말한다(각자 자기 LLM,
    이름이 불린 사람이 다음에 말하고 아니면 덜 말한 사람 순). 참가자를 비우면 깨어 있는 동네 단톡방 멤버(최대 10명).
    끝나면 기록 담당 LLM이 결론(결정/미결)을 정리해서 대화 채널에 올리고, 연대기의 진행 중인 일을 해결하거나 갱신하고,
    참가자 기억과 나머지 사람 받은편지함(깨우지 않음)에 남긴다. 비용은 발언 수 + 1회. 모임 중 매시 회차는 끝날 때까지 기다렸다가 돈다.
    결론이 안 나면 다음 날 20시에 같은 주제로 자동으로 다시 모인다(지난 경과/후보를 보고 시작, 최대 5차). 5차에서도 안 나면
    참가자가 각자 자기 LLM으로 후보 중 한 표씩 던지고(동률이면 결선, 그래도 동률이면 먼저 나온 안) 다수결로 정한다.
    정해진 결과(모임 결론/투표 결과)는 에이전트 전원의 영구 기억(기억 정리로도 안 지워짐) + 연대기 "이 동네에서 정해진 것"
    (모두의 지각에 계속 보임)으로 남는다.
    에이전트가 직접 모임을 제안할 수도 있다: 판단 때 공동의 일(진행 중인 일, 의견이 갈리는 문제)을 보고 `meeting`
    {주제, 이유, 범위(동네/회사), 시각}을 쓰면 동네 단톡방/회사 단톡방(없으면 대화 채널)에 제안이 올라가고 그 범위 사람들이
    깨어나 판단한다. `meeting_support`로 찬성이 제안자 포함 3명 모이면 오늘 그 시각 모임으로 확정, 6시간 안에 호응이 없으면
    흐지부지. 제안은 하루 3개, 확정되는 모임은 하루 2개까지. 이미 정해진 일/진행 중인 모임은 다시 제안하지 않는다.
    구영철(동네 통장, `"role": "통장"`, 2시간마다 판단)은 진행 중인 동네 일과 주민 불편/아이디어를 챙겨 모임을 열고 정해진 일을
    실천하도록 챙기는 사람. 동네 단톡방 멤버는 판단할 때 "동네를 더 살기 좋은
    곳으로 만들 작은 일"을 행동/단톡방/연락/모임 제안으로 옮길 수 있다 (관리자 개입 없이 주민들이 거리를 가꿔 가도록).
  - 영구 기록 저장소(`poring_food/store.py`, SQLite `storage/poring_food/world.db`): 기억(정리된 기억은 지우지 않고
    archived 표시), 세계 사건, 매시 판단을 이름/날짜 색인으로 보관 - jsonl처럼 매번 파일 전체를 훑지 않아 오래 써도 느려지지
    않는다. 처음 시작할 때 예전 jsonl(memories.jsonl, archive/*.jsonl)을 한 번 옮기고 원래 파일은 `*.imported`로 남긴다.
  - 테스트: `tests/` (가짜 LLM으로 회차/대화 상한/모임·투표/프로젝트/새 이웃/교체/기록 저장소/일정 규칙), `python -m pytest -q tests`.
    GitHub Actions(`.github/workflows/tests.yml`)가 PR과 main 푸시마다 3.11/3.12에서 pyflakes + pytest를 돌린다.
  - 세계 연대기(`poring_food/chronicle.py`): 가상 세계에서 일어난 일은 지우지 않는다.
    원본은 SQLite(world.db: 세계 사건/매시 판단/기억 - 정리된 기억도 지우지 않고 화제가 겹치면 다시 떠올림)에 영구 보관,
    대화(`dialogues.jsonl`)/단톡방(`group_chat.jsonl`)도 그대로 쌓인다.
    매일 4시 이후 첫 회차에 어제 하루를 LLM 1회로 요약(`chronicle.jsonl`: 전체본 + 공개본), 월요일엔 지난주, 1일엔 지난달 요약.
    진행 중인 일(`threads.json`, 예: 거리 이름 짓기 - 아직 결론 없음)은 해결될 때까지 모두의 지각에 보인다 - 여러 명에게 간
    관리자 사건/결론 없는 모임이 열고, 하루 요약/모임 결론이 갱신·해결한다. 에이전트 지각과 세계 엔진에는 공개본만
    (사적인 대화/속마음/회사 기밀 제외). `/포링푸드연대기 [날짜]`로 그날 요약(요약 전이면 원본)과 진행 중인 일을 본다.
  - 거리 프로젝트(`poring_food/projects.py`): 모임/투표로 정해진 일에 실제로 해 나갈 일이 있으면 LLM 1회로 프로젝트를
    만든다(단계 3~5개, 담당/도움, 동시에 3개까지). 에이전트는 판단 때 `project_work`{프로젝트, 이번 시간에 한 일}로 손을 보태고
    (담당 20 / 도움 15 / 그 밖 10, 프로젝트당 하루 최대 40 - 며칠에 걸쳐 된다), 단계를 넘을 때마다 채널에 진행 소식,
    끝나면 완료 소식. 완료된 프로젝트는 "우리 거리가 바뀐 것"으로 모두의 지각/세계 엔진에 영구히 남고 전원의 영구 기억이 된다.
    이틀 넘게 멈추면 담당자를 깨운다. `/포링푸드연대기`에서 진행 상황을 볼 수 있다.
  - 카톡 애순이 = 에이전트 애순이: 카톡 대화가 다음 회차 지각/기억으로 들어가고, 카톡 프롬프트에는 지금 실제 상황이 들어간다.
  - 판단에 실패하면(LLM 장애/형식 오류) 그 시간은 평소 루틴(규칙 일정)대로 - 방송이 끊기지 않는다.
- **인물 이름**: 애순이를 뺀 포링푸드/에린 로지스틱스 인물 이름을 한국 드라마 인물 이름으로 바꿨다가, 지금은 일본 판타지 애니메이션 인물로 다시 바꿨다(위 인물 목록). 몬스터 몸 묘사(촉수/가시/모래 등)는 사람에 맞게 고쳤다. 서버에 쌓인 기존 기록은 처음 한 번
  `poring_food/rename_migration.py`가 새 이름으로 바꾼다(`storage/poring_food/.names_v2_migrated`).

### BookOasis 3D 서재 연결 (`poring_food/lib3d_link.py`)
오아시스 거리의 서점 건물(BookOasis 3D 서재, bookoasis_assistant)과 거리를 "전화"와 "배달"로만 잇는다.
서재에는 서재 쪽 AI 직원(사서 한서윤 등)이 따로 있고, 이 봇의 인물들은 서재 바깥 사람이라 서로의 속은 모른다.
- **전화 받기** `POST /lib3d/call` (포링푸드 웹 서버 `PORING_WEBHOOK_PORT`, `Authorization: Bearer LIB3D_CALL_TOKEN`):
  3D 서재 [AI 직원]에서 대표의 '바깥 AI 주소'를 `http://<봇 서버>:<포트>/lib3d/call`로, 토큰을 `LIB3D_CALL_TOKEN` 값으로 넣으면
  서재에서 `@대표`로 부른 질문(`ask`)과 사서의 보고(`report`)가 여기로 온다. `LIB3D_CALL_AGENT`(기본 애순이)가 지금 자기 상태·기억을 보고
  자기 말투로 답한다(LLM 1회, 40초 안). 받은 일은 그 인물 받은편지함에 조용히 들어가 다음 판단 때 안다. LLM이 안 되면 빈 답 = "전화를 안 받음".
- **배달 보내기** `POST <LIB3D_URL>/api/lib3d/events` (`LIB3D_EVENT_TOKEN`): `LIB3D_DELIVERY_SEC`(10분)마다 북오아시스 신간
  (`LIB3D_DELIVERY_TYPES`, 성인 서재 제외)과 Plex 새 영상(`LIB3D_DELIVERY_VIDEO`, 숨길 라이브러리·성인 등급 제외)을 확인해서,
  새로 들어온 게 있으면 배달꾼(`LIB3D_COURIERS`, 비우면 편집국 사람 중 깨어 있는 사람)이 자기 말투 한마디와 함께 상자를 들고
  서재 1층 안내 데스크로 간다. 첫 확인은 기준점만 잡고, 3D 서재가 꺼져 있으면 기준점을 옮기지 않아 다음에 다시 보낸다.
  배달한 사람 받은편지함·기억에도 남는다. 상태: `storage/poring_food/lib3d_delivery.json`.
- 웹툰 다운로더의 회차 배달은 3D 서재가 직접 하므로, 봇이 북오아시스 신간을 배달하면 웹툰이 두 번 올 수 있다 -
  한쪽만 쓰려면 3D 서재 [AI 직원] > 배달의 '웹툰 다운로더가 받은 회차도'를 끄거나 `LIB3D_DELIVERY_TYPES`에서 그 서재를 뺀다.

## Redroid 패키지 감시 알림
- **감시/자동 삭제는 cron**이 한다: `scripts/redroid_check_packages.sh`가 15분마다 Redroid(192.168.0.50)의
  서드파티 앱 목록을 확인하고 허용 목록(카카오톡, Uptodown)에 없는 앱을 지운다. 봇이 재시작되거나
  죽어도 감시는 멈추지 않고, 봇에는 redroid 접속 권한이 없다.
  ```
  */15 * * * * /bin/bash /mnt/discord_bot_v2/scripts/redroid_check_packages.sh
  ```
- 스크립트는 **변동이 있을 때만** 결과를 `/mnt/redroid_watch/events.jsonl`에 JSON 한 줄로 추가한다
  (같은 이유로 계속 실패하는 삭제는 처음 한 번만 기록).
- **봇이 알린다**: `cogs/redroid_watch.py`가 1분마다 새 줄을 읽어서 LLM이 쓴 아메하나 말투 메시지로
  `REDROID_NOTIFY_CHANNEL_ID` 채널에 올린다. 보안 알림이라 LLM 문장에 패키지 이름이 빠지면 정해진
  문장 틀로 대신 보내고, 메시지 끝에는 실제 결과를 작은 글씨로 항상 붙인다. 봇이 꺼져 있던 동안의
  결과는 켜진 뒤 순서대로 올린다.

## 이미지 생성
- `ai/image_engine.py`가 단일 진입점 — 명령어(`cogs/image_gen.py`)와 자율대화가 이 함수 하나만 호출한다.
- 백엔드는 AI Horde 하나만 사용.
- 기본 모델은 `HORDE_DEFAULT_MODEL=Nova Anime XL` (기존 봇의 자율대화 기본 모델 승격 결정을 반영).
- **두 가지 방식 모두 지원**:
  - 진짜 디스코드 슬래시 명령어 (`/그림`, `/그림스타일`) — `cogs/image_gen.py`. 자동완성 목록을
    거쳐 파라미터를 채우는 인터랙션 방식.
  - 텍스트로 빠르게 치는 `/그림 프롬프트`, `/그림스타일 프롬프트 | 스타일명` — `cogs/chat.py`의
    `on_message`에서 직접 감지해서 처리 (슬래시 명령어 UI를 거치지 않고 한 번에 타이핑해서
    보내도 바로 인식됨, 예전 봇과 동일한 방식). 둘 다 같은 `ai/image_engine.generate_image()`와
    `core/concurrency.image_gen_pool`을 공유한다.

## 잔액 조회 / 관리자 머니 조정
- **`/잔고`, `/머니`** (조회, 누구나) — 원본 명령어 이름 그대로. 자기 잔액/빚을 보여준다
  (`core/game_engine.room_user()`로 카톡/디스코드 구분 없이 동일하게 동작).
- **`/머니설정 [@대상] 금액`** (관리자 전용, 디스코드에서만) — `core/money_system.set_balance()`로
  잔액을 원하는 값으로 **절대 설정**한다. `transaction()`과 달리 빚 자동상환이나 잔액 부족
  체크를 타지 않는다 (관리자가 의도적으로 정확한 숫자를 넣는 용도라서). 대상 생략 시 본인 계정.
  슬래시 명령어(`cogs/admin.py`)와 텍스트 명령(`cogs/chat.py`) 둘 다 지원.
- **`/머니설정카톡 방ID 유저ID 금액`** — 카톡 유저를 대상으로 같은 걸 한다 (멘션이 안 되니 방ID/유저ID를
  직접 입력).
- **관리자 판별**: `.env`의 `ADMIN_DISCORD_IDS`(디스코드 유저ID, comma-separated)에 등록된
  사람만 사용 가능. **카톡 릴레이 메시지로는 관리자 명령을 쓸 수 없다** — 카톡 메시지의
  `message.author`는 브릿지 계정이라 실제 관리자인지 구분이 안 되기 때문.
- **참고**: 채팅으로 자동 지급되는 10원은 지금 카톡 메시지에만 붙고(`app_kakao_handler` 원본
  동작 그대로), 순수 디스코드 채팅에는 안 붙는다 — 원한다면 확장 가능, 별도 결정 필요.

## 미니게임 7종
- 원본 게임 파일(`game_rps.py`, `game_dice.py`, `game_slot_machine.py`, `game_dragontiger.py`,
  `game_dice_poker.py`, `game_blackjack.py`, `game_baccarat_20260609.py`)을 확인해서
  **베팅 검증 → 일일 횟수 제한 → 잔액 체크 → 판정 → `money_system.transaction()` 정산** 흐름과
  일일 제한 횟수를 원본 값 그대로 이식했다 (`core/game_engine.py`).
- **배당 재조정**: 원본 배율 그대로면 기대 회수율이 주사위 142%, 슬롯머신 370%, 바카라('짝' 고정)
  105%로 100%를 넘어서 걸기만 해도 머니가 무한히 불어났다. 주사위(더블 2.5배 / 8 이상 1.4배 /
  7은 절반 회수), 슬롯머신(2개 일치 1.2배, 3개 일치는 희귀도 비례 약 2~63배), 바카라(홀 2배 /
  짝 1.8배)만 조정해서 모든 게임의 회수율이 100% 이하(약 89~97%, 가위바위보만 100%)가 되게 했다.
- **딱 하나 다른 점**: 원본은 PIL로 카드/주사위/슬롯 이미지를 그려서 보여줬는데, 그 이미지
  에셋(`game_asset_manager.py`가 참조하는 카드·주사위 그림 파일들)을 이 프로젝트로 가져오지
  못해서 **결과를 텍스트로 단순화**했다. 슬롯머신은 원본이 라그나로크M 카드 RAG 데이터(외부
  jsonl)에 의존했는데 그것도 없어서 고정 이모지 심볼(🍒🍋🔔⭐7️⃣)로 대체했다 — 희귀
  심볼일수록 3연속 적중 시 배당이 커지는 규칙은 유지(배율 값은 위 재조정 참고).
- 명령어: `/가위`, `/바위`, `/보`(각 일일 5회), `/주사위`(일일 10회), `/용호`(용/호랑이/무승부,
  일일 5회), `/다이스포커`(일일 5회), `/블랙잭`(일일 5회), `/바카라`(홀/짝, 일일 5회),
  `/슬롯머신`(일일 5회).
- **슬래시 명령어**(`cogs/games.py`, 디스코드 네이티브 유저 전용)와 **텍스트 명령**
  (`cogs/chat.py`, 카톡+디스코드 둘 다 - 카톡은 슬래시 인터랙션을 못 쓰니 텍스트가 유일한
  경로)가 `core/game_engine.py`의 같은 함수를 공유한다.
- room_id/user_id 규칙은 원본(`parse_user_info`)과 동일: 카톡은 방ID/회원번호로 분리, 순수
  디스코드 유저는 원본 폴백 그대로 room_id=user_id=author_id.
- **머니 시스템 동작 검증**: 채팅 보상 병합, 잔액 부족 차단, 게임별 일일 횟수 제한, 빚 10%
  자동 상환, 하루 대출 중복 방지, 7개 게임 전부(잘못된 입력 방어 포함)를 시뮬레이션 테스트로
  확인했다 — 전부 정상 동작.

## 날씨 / 환율 / 주식
- 원본 저장소를 다시 확인해보니 `app_command_handler.py`에 30개 이상의 명령어가 라우팅되어
  있었다 (미니게임 7종, 날씨/환율/주식, 라그나로크M RAG 연동, mbti, 운세 등). 미니게임 7종과
  날씨/환율/주식은 이식 완료했다.
- `ai/local_tools.py` — 날씨(Open-Meteo), 환율(Frankfurter/ECB 기준), 주식(Yahoo Finance
  비공식 차트 API) 조회 함수를 LangChain `@tool`로 감쌌다. 전부 API 키가 필요 없는 공개
  API라, 원본 `weather_district.py`/`weather_nation.py`/`exchange.py`/`stock.py` 소스를
  확보하지 못해서 새로 작성했다 (원본을 구하면 교체 가능).
- **명령어와 자연어 대화가 항상 같은 데이터를 쓴다** — `cogs/lookup.py`(슬래시 명령어),
  `cogs/chat.py`의 텍스트 명령(`/날씨`, `/전국날씨`, `/환율`, `/주식`), 그리고
  `ai/rag_engine.py`(아메하나에게 자연어로 직접 물어볼 때)가 전부 `ai/local_tools.py`의
  같은 함수를 호출한다.
- `ai/rag_engine.py`는 이제 매 호출마다 로컬 도구(+MCP 도구)를 전부 LLM에 바인딩해두고,
  필요하다고 판단하면 LLM이 알아서 tool_calls를 발생시켜 호출한다 (최대 4턴 왕복). 예전엔
  의도 분류(needs_mcp) 후 필요할 때만 도구를 붙이는 방식이었는데, 분류가 틀려서 도구가
  안 붙는 경우를 없애려고 항상 바인딩하는 쪽으로 단순화했다.

## 운세 / MBTI
- **운세** (`core/fortune.py`) — 원본 `fortune.py`를 그대로 이식. 네이버 검색 결과를
  `requests`+`BeautifulSoup`(lxml)로 스크레이핑한다 (동기 함수라 원본처럼 스레드풀에서 실행).
  디스코드엔 마크다운 포함 텍스트를, 카톡엔 마크다운 걷어낸 텍스트를 보내는 것도 원본과 동일.
  **주의**: 네이버가 요청을 403으로 막는 경우가 있다 (스크레이핑이라 원래도 불안정한 방식) —
  서버 환경에서 직접 테스트 필요.
- **MBTI** (`core/mbti.py`) — 원본 `mbti_system.py`를 확보해서 그 로직으로 교체했다 (이전에
  못 찾아서 "자기 신고형 등록/조회"로 추측 구현했던 버전은 폐기). `/mbti [대상]`(대상 생략 시
  본인)을 치면, **같은 방/채널 안에서 그 사람이 보낸 최근 대화(최대 100개, SQLite
  `conversation_store`에서 조회)를 모아 LLM이 MBTI를 분석**해준다. 메시지가 5개 미만이면
  분석 불가 안내가 나온다 (원본과 동일한 기준).
  원본과 다른 점 2가지: (1) 로그 소스가 katalk_log JSONL → SQLite로 바뀌었고, (2) LLM 호출이
  google-genai(Gemini 직접 호출) → 이 프로젝트가 이미 쓰는 LiteLLM 프록시 경유로 바뀌었다
  (별도 Gemini API 키 관리가 필요 없어짐). "애순이 현재 기분" 인트로는 이 프로젝트에 그
  페르소나 모듈이 없어서 뺐다.
- 둘 다 슬래시 명령어(`cogs/lookup.py`)와 텍스트 명령(`cogs/chat.py`, `/운세 양띠`, `/mbti`)
  양쪽 다 지원한다. MBTI는 대화 기록이 있는 채널(카톡 연동 채널 또는 `DISCORD_LOG_CHANNEL_IDS`)
  에서만 동작한다.

## 개미소리 / 위성사진
- **개미소리** (`core/ant_voice.py`) — 원본 `ant_voice_gen.py`를 그대로 이식. 원본 소스
  이미지(`ant_source.webp`)와 폰트(`NanumGothicCoding.ttf`)는 원본 저장소(Public)에서
  최초 1회 다운로드해 `storage/assets/`에 캐싱한다. **실제로 이미지 생성까지 테스트 완료.**
- **위성사진** (`core/satellite.py`) — **[주의] 원본 `satellite.py` 소스를 확보하지 못해서
  새로 작성했다** (저장소 파일 목록에서 링크를 못 찾음). 히마와리-9 실시간 위성사진
  (NICT 제공, `himawari8.nict.go.jp`, 무료/API 키 불필요)을 가져온다. **[검증 안 됨]** 이
  작업 환경의 네트워크 정책이 해당 도메인을 막고 있어서 실제 호출을 테스트하지 못했다 —
  서버에 배포한 뒤 `/위성사진` 직접 확인 필요.
- 카톡 쪽 이미지 전송은 `core/katalk_bridge.send_image()`가 담당한다 — 원본 `katalk_webhook.py`의
  `send_katalk_image_webhook`과 동일한 엔드포인트/payload(`{"type": "image", "room", "data": base64}`)로
  확인 완료.
- 슬래시 명령어(`cogs/fun.py`)와 텍스트 명령(`cogs/chat.py`, `/개미소리 내용`, `/위성사진`)
  둘 다 지원.

## MCP 서버 연동 (BookOasis)
- `config/mcp_servers.yaml`에 BookOasis의 `tools/mcp_server.py`를 SSH+`docker exec`로 접속하는
  stdio MCP 서버로 등록했다. SSH 키 기반 무인증 접속이 전제 (MCP는 대화형 비밀번호 입력이
  안 되므로 필수).
- **연결 정보 확정 완료** — `root@192.168.0.31`, 컨테이너 `bookoasis`, 스크립트 경로
  `/app/tools/mcp_server.py`. SSH 키(`/root/.ssh/id_ed25519_bookoasis`) 인증도 확인됨.
- `ai/prompts.py`의 `RESPONSE_SYSTEM_PROMPT`에 "bookoasis"와 "북오아시스"가 같은 서비스를
  가리킨다는 걸 명시해서, 자연어 대화에서 어느 이름으로 불러도 관련 도구를 쓰도록 했다.
- **안정성 보완**: `ai/mcp_manager.py`의 `init_mcp()`가 예외를 흡수하도록 고쳤다 — MCP 연결
  실패(SSH 오류, 컨테이너 없음, 경로 오류 등)가 `setup_hook()` 맨 앞에서 무방비로 터지면
  봇 전체가 크래시 루프에 빠지는 문제가 있었음. 이제 MCP가 실패해도 나머지 기능은 정상 기동.

## 라그나로크M RAG 연동 — 방향성만 정리 (아직 구현 안 함)
원본은 `/가이드`, `/검색`, `/카뽑`(카드확률), `/안전제련`, `/어구`(어비스홀 타이머) 5개
명령어가 라그나로크M 게임 데이터(RAG 벡터DB + `card_probabilities.jsonl`)에 물려있었다.
전체를 이식하려면 아래 순서가 필요하다:

1. **데이터 소스 확보** — 원본의 `db/`(chroma 벡터DB), `card_probabilities.jsonl`,
   `guide_data.txt`를 가져오거나, [[discord-bot-romel-scraper]] 스크래퍼로 처음부터
   다시 수집해야 한다. 데이터 초기화 결정(카톡 로그/벡터DB 미이관)과 같은 맥락 — 이 RAG
   데이터도 새로 쌓을지, 예전 걸 가져올지부터 정해야 한다.
2. **벡터스토어 선택** — 기존 Chroma를 그대로 쓸지, LangChain 생태계에 맞춰 다른 걸(FAISS 등)
   쓸지. `ai/rag_engine.py`가 이미 LangChain 기반이라 `langchain_community.vectorstores`로
   붙이는 게 제일 자연스럽다.
3. **도구로 노출** — `ai/local_tools.py`에 있는 날씨/환율/주식과 같은 패턴으로
   `@tool async def search_ragm_guide(query: str)`, `get_card_probability(card_name: str)`
   같은 함수를 만들어서 `LOCAL_TOOLS`에 추가하면, `/가이드`·`/검색`·`/카뽑` 슬래시 명령어와
   "라그나로크 카드확률 알려줘" 같은 자연어 질문이 **동시에** 해결된다 (날씨/환율처럼 명령어와
   대화가 같은 함수를 공유하는 패턴을 그대로 재사용).
4. **어비스홀 타이머**(`/어구`)는 RAG 검색이 아니라 시간 계산 로직이라 별도 함수로 분리하는 게
   맞다 - 원본 `abyss_manager.py` 확인 필요.
5. **안전제련**(`/안전제련`)은 확률 계산기 성격이라 `card_probabilities_module.py`처럼
   순수 계산 로직일 가능성이 높다 - 이것도 원본 확인 후 이식하면 됨.

**제안**: 1번(데이터 소스)부터 정하고 시작하는 게 순서상 맞다. 원본 벡터DB/jsonl을 서버에서
가져올 수 있으면 그걸 쓰고, 없으면 스크래퍼를 다시 돌려야 해서 시간이 걸린다.

## 아직 안 된 것 (TODO)
- [x] **버그 수정**: Plex 검색 결과처럼 도구 결과가 길게 나올 때 LLM이 답변에 그대로 옮겨 담으면, 디스코드 메시지 길이 제한(2000자)을 넘겨서 `discord.errors.HTTPException: Invalid Form Body`로 전송 자체가 실패하고 "대답을 못 만들었어요" 폴백으로 빠지던 버그. `cogs/chat.py`에 `_send_chunked()` 추가해서 `_reply()`/`_send_game_result()`가 2000자 넘는 응답을 자동으로 여러 메시지로 나눠 보내도록 수정. 청크 분할 로직 테스트(짧은 텍스트/정확히 2000자/2001자/5000자 케이스) 완료
- [x] **버그 수정**: MCP 서버가 여러 개(BookOasis/포링푸드/Plex 등)일 때 도구 이름이 겹치면(예: BookOasis와 Plex 둘 다 `get_library_stats`) Gemini가 "Duplicate function declaration" 오류로 대화 자체를 거부하던 버그. `ai/mcp_manager.py`를 서버별로 따로 연결해서 모으는 방식으로 바꾸고, 이름이 겹치면 나중 서버 쪽을 `{서버이름}_{도구이름}`으로 자동 개명하도록 수정 - 서버 하나가 실패해도 그 서버만 건너뛰고 나머지는 정상 연결됨(기존엔 하나가 실패하면 전체가 빈 목록이 됐음). 시뮬레이션으로 충돌 해결 로직 검증 완료
- [x] **버그 수정**: 미니게임 텍스트 명령(`/가위`, `/주사위` 등)이 인자 없이 명령어만 쳤을 때 조건 매칭이 `"/가위 "`처럼 끝 공백을 요구해서, 공백 없는 bare 명령("/가위"만)은 아무 조건에도 안 걸려 조용히 무시되던 버그 수정 - 이제 `content.strip() in GAME_BARE_COMMANDS`로 잡아서 사용법 안내가 뜬다
- [x] **버그 수정**: 여러 텍스트 명령의 "사용법 안내"/"입력 오류"/"실패" 메시지가 디스코드에만 가고 카톡으로는 안 가던 버그 일괄 수정 (`_handle_game_rps`/`_handle_game_bet_only`/`_handle_game_choice`/`_handle_lookup`/`_handle_text_image_command`/`_safe_reply`/개미소리/위성사진/MBTI의 에러·안내 분기들 - 전부 `message.reply()` 단독 호출이라 카톡 전송이 빠져있었음). 정상 결과는 원래도 `_send_game_result`로 잘 가고 있었고, **입력이 잘못됐을 때 나오는 안내 메시지들만** 빠져 있었음.
- [x] **버그 수정**: `/날씨`, `/전국날씨`, `/환율`, `/주식` 텍스트 명령이 디스코드에만 답하고 카톡으로는 전송 안 하던 버그 (`_handle_lookup`에 카톡 전송 누락) 수정
- [x] **버그 수정**: `/그림`, `/그림스타일` 텍스트 명령이 실제 발신자(카톡 유저 포함)를 무시하고 항상 디스코드 유저로 취급하던 버그 (`_handle_text_image_command`가 `user`를 안 받고 내부에서 디스코드로 재생성) 수정 - 머니 계정이 엉뚱하게 잡히고 카톡 전송도 안 되고 있었음
- [x] `/잔고` 조회 + 관리자 `/머니설정` 잔액 강제 조정 기능 추가
- [x] 미니게임 7종(바카라/블랙잭/드래곤타이거/가위바위보/주사위/슬롯머신/다이스포커) 이식 — 결과 표시는 텍스트로 단순화 (이미지 에셋 없음)
- [x] 운세(`core/fortune.py`, 원본 그대로) / MBTI(`core/mbti.py`, 원본 확보해서 교체 - SQLite+LiteLLM으로 어댑팅) 이식
- [x] 로또는 폐기하기로 함 (스케줄 추첨 방식이라 성격이 다름)
- [ ] 라그나로크M RAG 연동 — 방향성만 정리됨, 데이터 소스 확보부터 필요 (위 섹션 참고)
- [x] 개미소리(`core/ant_voice.py`, 원본 그대로 - 테스트 완료) / 위성사진(`core/satellite.py`, 원본(기상청 KMA API) 확보해서 교체 - 이 환경 네트워크 정책상 미검증, 서버에서 확인 필요) 이식
- [x] `core/katalk_bridge.py` 원본 `katalk_webhook.py` 소스 확보해서 정확한 엔드포인트/payload로 교체 완료 (테스트로 검증)
- [x] 카톡통계(`/월간카톡`, `/카톡순위`)/오늘대화요약(`/오늘대화요약`) 이식 완료 — **[주의] 원본 소스를 못 구해서 새로 작성함** (`core/katalk_stats.py`). SQLite 대화 로그(`core/conversation_store.py`)를 유저별로 집계하는 방식으로 구현 - `/카톡순위`(오늘/이번달 TOP5), `/월간카톡`(이번 달 전체 통계), `/오늘대화요약`(LLM으로 오늘 대화 요약, 메시지 5개 미만이면 스킵). 순위/통계는 시뮬레이션 테스트로 검증 완료, 요약은 메시지 수집·프롬프트 구성까지 검증(실제 LLM 호출은 이 환경에 API 키가 없어 미검증 - mbti와 동일한 한계)
- [ ] 나머지 기타 명령어(쿠폰 등) 이식 여부 결정
- [x] `core/money_system.py` 원본 소스로 교체 완료
- [x] `core/discord_channel_log.py` 역할 → `core/conversation_store.py`(SQLite)로 흡수 완료
- [x] `ai/rag_engine.py`의 tool_calls 실행 루프 완성 (날씨/환율/주식 도구 연동과 함께)
- [x] `config/mcp_servers.yaml`에 BookOasis MCP 서버 접속정보 확정 (`root@192.168.0.31`, 컨테이너 `bookoasis`, `/app/tools/mcp_server.py`)
- [x] systemd 서비스 파일 (`deploy/discord_bot_v2.service`)
- [x] 새 GitHub 저장소 초기 커밋 스크립트 (`scripts/init_new_repo.sh`)
- [x] ~~포링푸드 쪽 파서를 새 저장 방식(SQLite)에 맞춰 업데이트~~ → **정정: 포링푸드는 애초에 카톡 로그를 안 읽는다** (전체 소스 확인 완료, `loader.py`가 자기 저장소의 조직도/이슈/페르소나 JSON만 읽음). 유일한 실제 연결은 카톡 브릿지 서버 공유(코드 공유 아님)와, 포링푸드가 `aesun_current_status.json`에 상태를 쓰는 것뿐.
- [x] **애순이 상태 조회를 파일 공유 방식에서 MCP 서버 방식으로 전환** — 포링푸드가 discord_bot_v2 폴더에 파일을 쓰는 방식(`aesun_current_status.json` 공유)은 "포링푸드가 독립된 개체"라는 원칙과 안 맞아서 폐기했다. 대신 BookOasis와 같은 패턴으로 포링푸드 쪽에 `mcp_server.py`(stdio MCP 서버, `get_current_status` 도구)를 추가하고, `config/mcp_servers.yaml`에 `poring_food` 항목으로 등록했다 — 같은 서버라 SSH 없이 바로 `python3`로 실행한다. `ai/local_tools.py`의 `get_poring_food_status()`와 `integrations/poring_food_bridge.py`(직접 파일 읽기 방식)는 제거했고, `PORING_FOOD_STATUS_JSON_PATH` 설정도 뺐다.
- [ ] **포링푸드 쪽 적용 필요** — `/mnt/user-data/outputs/poring_food_mcp_server.py`를 포링푸드 저장소에 `mcp_server.py`로 추가, `pip install mcp`, `config.py`의 `STATUS_OUT_PATH`를 포링푸드 자기 폴더 안(`os.path.join(BASE_DIR, "aesun_current_status.json")`)으로 변경 필요. 이제 discord_bot_v2 폴더에는 아무것도 안 씀.
- [x] **페르소나 분리**: 이 봇을 "아메하나"로, 포링푸드는 "애순이"로 유지하기로 결정 - 호출어(`core/autonomous_reply.py`의 `CALL_TRIGGER_WORDS`), 자율응답 기본 키워드(`AUTO_REPLY_TRIGGER_KEYWORDS`), 시스템 프롬프트(`ai/prompts.py`), MBTI 분석 프롬프트(`core/mbti.py`) 전부 "아메하나"로 교체 완료. 포링푸드 쪽 코드/설정은 건드리지 않음 (별도 프로젝트, 매시 3분 공장일지 발송은 그대로 유지)
- [x] 디스코드→카톡 전송 엔드포인트 확인/구현 완료 (`core/katalk_bridge.py`, 원본 `katalk_webhook.py` 그대로 이식)
- [ ] `KATALK_LINKED_CHANNEL_IDS`에 브릿지의 실제 스레드 ID 목록(방별 매핑 + 기본 스레드) 채워넣기

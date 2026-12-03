"""시설 담당: 담당자 정하기(교대 중이면 같은 소속), 프롬프트, 조율 회의(담당자 발언 -> 조정자 결론)."""
from poring_food import loadshed, stewards


def _ag(name, company="ZEEPS 편집국"):
    return {"name": name, "company": company, "sleep": [2, 7], "profile": "", "speech": ""}


def test_steward_fallback(monkeypatch):
    agents = [_ag("애순이"), _ag("정하린"), _ag("최준혁"), _ag("소라", "ZEEPS 영상콘텐츠팀")]
    monkeypatch.setattr("poring_food.agents._base_agents", lambda: agents + [_ag("강태오")])
    assert stewards.steward("bookoasis", agents) == "정하린"
    assert stewards.steward("assistant", agents) == "최준혁"      # 강태오가 쉬는 중 -> 같은 편집국 사람
    assert stewards.steward("plex", agents) == "소라"
    monkeypatch.setenv("PORING_STEWARDS", "bookoasis=최준혁, nope=x")
    assert stewards.steward("bookoasis", agents) == "최준혁"
    assert stewards.for_name("bookoasis_assistant.service") == "assistant"


def test_prompt_block(monkeypatch):
    agents = [_ag("애순이"), _ag("강태오"), _ag("소라", "ZEEPS 영상콘텐츠팀")]
    monkeypatch.setattr(loadshed, "_load", lambda: {"hosts": {"plex01": {"stage": 4, "playing": 2, "struggling": True,
        "throttled": {"unit:bookoasis_assistant.service": {"name": "bookoasis_assistant.service"}}}}})
    b = stewards.prompt_block("강태오", agents)
    assert "원고 운반 자동화 봇" in b and "늦춰 둠" in b and "시청·독서" in b
    assert "재생 2개" in stewards.prompt_block("소라", agents) and "버벅임" in stewards.prompt_block("소라", agents)
    assert "전체 조정" in stewards.prompt_block("애순이", agents)
    assert stewards.prompt_block("없는사람", agents) == ""


def test_council(monkeypatch):
    agents = [_ag("애순이"), _ag("강태오"), _ag("정하린"), _ag("소라", "ZEEPS 영상콘텐츠팀"), _ag("이나연", "ZEEPS 영상콘텐츠팀")]
    monkeypatch.setattr("poring_food.agents.load_agents", lambda: agents)
    monkeypatch.setattr("poring_food.chronicle.record_event", lambda *a, **k: None)
    monkeypatch.setattr("poring_food.memory.remember", lambda *a, **k: None)
    posts, heard = [], []

    def speak(key, name, user):
        heard.append((key, name, user))
        return {"assistant": "대여권 놓치면 손해예요", "plex": "저녁엔 손님이 많아요", "ff": "새벽엔 새로 고침이 돌아요"}.get(key, "")

    res = stewards.council("기다무 시간대", "추천 08~18시", ["assistant", "plex", "ff", "bookoasis"], '{"apply": true}',
                           speak=speak, conclude=lambda u: {"apply": True, "start": 8, "end": 18, "say": "낮으로 하자"},
                           post=lambda n, t: posts.append((n, t)))
    assert [k for k, _, _ in heard] == ["assistant", "plex", "ff", "bookoasis"]
    assert "대여권 놓치면" in heard[1][2]                         # 앞사람 말을 듣고 말한다
    assert [line["speaker"] for line in res["lines"]] == ["강태오", "소라", "이나연"]   # 빈 말은 안 올림
    assert res["decision"]["start"] == 8 and res["chair"] == "애순이"
    assert posts[-1][0] == "애순이" and "낮으로 하자" in posts[-1][1] and len(posts) == 4


def test_key_people_uses_stewards():
    agents = [_ag("권지아", "오아시스 거리"), _ag("권태준", "오아시스 거리"), _ag("강태오"), _ag("소라", "ZEEPS 영상콘텐츠팀"),
              _ag("애순이")]
    got = loadshed.key_people(["bookoasis_assistant.service"], agents)
    assert got[:2] == ["권지아", "권태준"] and "강태오" in got and "소라" in got
    assert "애순이" in loadshed.key_people(["서버 경보"], agents)


def test_tool():
    from poring_food import tools
    assert "get_town_stewards" in {t.name for t in tools.PORING_FOOD_TOOLS}


def test_role_agents_limit(monkeypatch):
    """PORING_ROLE_AGENTS(기본 5): 중요한 시스템 담당자부터 5명만 남기고, 빠진 담당자의 시스템은 BACKUP을 따라 남은 사람에게"""
    monkeypatch.setenv("PORING_ROLE_ONLY", "1")
    monkeypatch.delenv("PORING_ROLE_AGENTS", raising=False)
    monkeypatch.delenv("PORING_STEWARDS", raising=False)
    kept = stewards.kept_names()
    assert kept == ["애순이", "소라", "권지아", "정하린", "이나연"]
    assert stewards.role_names() == set(kept)
    owner = {k: stewards._assigned(k) for k in stewards.SYSTEMS}
    assert set(owner.values()) <= set(kept)                       # 모든 시스템에 남은 사람이 담당
    assert owner["assistant"] == "정하린" and owner["tautulli"] == "소라" and owner["litellm"] == "권지아"
    assert stewards.roles_of("정하린") == ["bookoasis", "assistant", "upload"]
    agents = [_ag(n) for n in kept]
    monkeypatch.setattr("poring_food.agents._base_agents", lambda: agents)
    assert stewards.steward("clamav", agents) == "권지아"
    assert "원고 운반 자동화 봇" in stewards.prompt_block("정하린", agents)
    monkeypatch.setenv("PORING_ROLE_AGENTS", "3")
    assert stewards.kept_names() == ["애순이", "소라", "권지아"] and stewards._assigned("bookoasis") == "애순이"
    monkeypatch.setenv("PORING_ROLE_AGENTS", "0")                 # 0이면 예전처럼 담당자 모두 (12명)
    assert len(stewards.kept_names()) == 12 and stewards._assigned("assistant") == "강태오"


def test_work_block(monkeypatch):
    """지금 돌아가는 일(재생·서버가 하는 일)을 담당자와 함께 - 그 일을 열심히 해내는 이야기를 하게"""
    from poring_food.clock import now_kst
    agents = [_ag("애순이"), _ag("강태오"), _ag("소라", "ZEEPS 영상콘텐츠팀")]
    monkeypatch.setattr("poring_food.agents._base_agents", lambda: agents)
    at = now_kst().isoformat(timespec="seconds")
    data = {"hosts": {"plex01": {"at": at, "playing": 1, "cause": {"cause": "webtoon", "top": "wtm 80%", "at": at}},
                      "old": {"at": "2000-01-01T00:00:00", "playing": 5, "cause": {"cause": "encode", "at": "2000-01-01T00:00:00"}}}}
    b = stewards.work_block(data, agents)
    assert "영상 재생 1개" in b and "웹툰·원고 내려받기" in b and "wtm 80%" in b and "강태오" in b
    assert "인코딩" not in b and "재생 5개" not in b          # 오래된 측정은 뺀다
    assert "최대한" in b and "주제가 아니다" in b
    idle = stewards.work_block({"hosts": {"plex01": {"at": at, "playing": 0}}}, agents)
    assert "밀린 일" in idle
    assert stewards.work_block({"hosts": {}}, agents) == ""
    monkeypatch.setattr(loadshed, "_load", lambda: data)
    assert "지금 돌아가는 일" in stewards.prompt_block("강태오", agents)


def test_work_block_many(monkeypatch):
    """여러 일이 함께 돌면 다 잡는다 (CPU 많이 쓰는 순서로), 기준 아래의 자잘한 것은 뺀다"""
    from poring_food import loadcause
    from poring_food.clock import now_kst
    agents = [_ag("애순이"), _ag("강태오"), _ag("소라", "ZEEPS 영상콘텐츠팀"), _ag("이나연", "ZEEPS 영상콘텐츠팀")]
    monkeypatch.setattr("poring_food.agents._base_agents", lambda: agents)
    at = now_kst().isoformat(timespec="seconds")
    c = loadcause.classify([(120.0, "ffmpeg -i a -progress pipe:1 out.mp4"), (90.0, "python wtm downloader"),
                            (30.0, "rclone move x y"), (3.0, "clamscan /")], None, 0)
    assert c["names"]["encode"] == "-progress pipe:1" and c["names"]["webtoon"] == "wtm"
    b = stewards.work_block({"hosts": {"plex01": {"at": at, "playing": 0, "cause": dict(c, at=at)}}}, agents)
    assert "인코딩 (-progress pipe:1 120%)" in b and "웹툰·원고 내려받기와 북오아시스 입고 (wtm 90%)" in b and "Plex 새 영상 내려받기·입고 (rclone 30%)" in b
    assert b.index("인코딩") < b.index("웹툰") < b.index("Plex 새 영상")    # 많이 쓰는 순서
    assert "바이러스" not in b                                                 # 3%는 기준 아래

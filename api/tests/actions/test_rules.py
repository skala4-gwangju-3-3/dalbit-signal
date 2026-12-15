"""예방 조치 규칙표(순수)."""
from app.domain.actions import rules


def texts(level, adj):  # noqa: ANN001, ANN201
    return [(a.text, a.due_time) for a in rules.actions_for(level, adj)]


def test_green_has_no_actions():
    for adj in ("adjacent", "one_block", "apart"):
        assert texts("green", adj) == []


def test_yellow_adjacent_outdoor_only():
    assert texts("yellow", "adjacent") == [("야외석 22시 정리", "22:00")]
    assert texts("yellow", "one_block") == [] and texts("yellow", "apart") == []


def test_red_adds_pickup_and_path():
    got = texts("red", "adjacent")
    assert got == [("야외석 22시 정리", "22:00"), ("21시 30분 수거 1회 추가", "21:30"), ("통행로 확보 확인", "21:00")]
    assert texts("red", "apart") == [("21시 30분 수거 1회 추가", "21:30"), ("통행로 확보 확인", "21:00")]


def test_text_limits_and_due_format():
    import re

    for lvl in ("yellow", "red"):
        for a in rules.actions_for(lvl, "adjacent"):
            assert len(a.text) <= 60 and re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", a.due_time)


def test_worst_signal_prefers_higher_score_first_on_tie():
    rows = [{"hour": 18, "score": 50.0}, {"hour": 22, "score": 62.0}, {"hour": 0, "score": 62.0}]
    assert rules.worst_signal(rows)["hour"] == 22
    assert rules.worst_signal([]) is None

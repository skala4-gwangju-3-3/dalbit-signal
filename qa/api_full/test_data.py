"""데이터 정합성(DATA-01~06): 운영 현황 숫자 = API = DB, 7일 리포트 = DB, 신호 점수 = 근거, 가상 신고 토글.
다른 작업자가 동시에 신고를 만들 수 있다 → 같은 비교를 최대 3번 다시 재고, 계속 어긋날 때만 실패로 본다.
"""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from conftest import area_ids_db, new_report, report_id, sql, validate_response

BASE = "r.archived_at is null and not r.is_sandbox and r.status <> 'hidden'"


def _stable(fn, tries: int = 8):
    # 두 번 부르는 사이에 같은 때 도는 화면 시험이 [QA시험] 신고를 만들거나 정리(is_test)하면 차이가 1 흔들린다
    # (12/17 다른 시험과 동시에 돌릴 때 113≠114가 1회 나왔고 단독 재실행은 통과) → 같은 값이 나올 때까지 더 기다린다.
    last = None
    for _ in range(tries):
        a, b = fn()
        if a == b:
            return a, b
        last = (a, b)
        time.sleep(2)
    return last


def _db_tab_counts(include_synthetic: bool = True) -> dict[str, int]:
    syn = "" if include_synthetic else " and not r.is_synthetic"
    return sql(
        "select count(*) filter (where r.needs_review and v.effective_status in ('received','assigned','acked','resolved'))::int as review,"
        " count(*) filter (where v.effective_status in ('received','assigned','acked'))::int as open,"
        " count(*) filter (where v.effective_status = 'resolved')::int as awaiting_reply,"
        " count(*) filter (where v.effective_status in ('replied','escalated'))::int as done,"
        f" count(*)::int as \"all\" from app.reports r join app.v_report_state v on v.id = r.id where {BASE}{syn}"
    )[0]


def test_data01_list_counts_equal_db(api):
    a, b = _stable(lambda: (api("ops").get("/api/v1/reports?limit=1").json()["counts"], _db_tab_counts()))
    assert a == b, f"API counts {a} != DB {b}"


def test_data04_synthetic_toggle_changes_by_synthetic_count(api):
    def pair():
        on = api("ops").get("/api/v1/reports?limit=1&include_synthetic=true").json()["counts"]["all"]
        off = api("ops").get("/api/v1/reports?limit=1&include_synthetic=false").json()["counts"]["all"]
        syn = sql(f"select count(*)::int as n from app.reports r where {BASE} and r.is_synthetic")[0]["n"]
        return on - off, syn
    a, b = _stable(pair)
    assert a == b and b > 0, f"포함-제외 차이 {a} != 합성 {b}"
    # 지표도 같은 차이
    to = datetime.now(UTC) + timedelta(minutes=1)
    frm = to - timedelta(days=15)
    q = {"from": frm.isoformat(), "to": to.isoformat()}
    def metr():
        m_on = api("ops").get("/api/v1/metrics/summary", params={**q, "include_synthetic": "true"}).json()
        m_off = api("ops").get("/api/v1/metrics/summary", params={**q, "include_synthetic": "false"}).json()
        assert m_off["synthetic_count"] == 0
        return m_on["received"] - m_off["received"], m_on["synthetic_count"]

    a, b = _stable(metr)
    assert a == b, f"지표: 포함-제외 {a} != 합성 {b}"


def test_data05_tab_item_count_equals_counts(api):
    for tab in ("review", "open", "awaiting_reply", "done", "all"):
        def pair(tab=tab):
            j = api("ops").get(f"/api/v1/reports?tab={tab}&limit=200").json()
            n = j["counts"][tab]
            return (min(len(j["items"]), 200), min(n, 200))
        a, b = _stable(pair)
        assert a == b, f"탭 {tab}: 줄 {a} != 숫자 {b}"


def _metrics_db(frm: datetime, to: datetime, include_synthetic: bool) -> dict[str, Any]:
    w = (" where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden'"
         " and r.created_at >= %(f)s and r.created_at < %(t)s and (%(s)s or not r.is_synthetic)")
    p = {"f": frm, "t": to, "s": include_synthetic}
    a = sql("select count(*)::int as received, count(*) filter (where r.resolved_at is not null)::int as processed,"
            " count(*) filter (where r.status='escalated')::int as escalated from app.reports r" + w, p)[0]
    cats = {x["k"]: x["n"] for x in sql("select r.category::text as k, count(*)::int as n from app.reports r" + w + " group by 1", p)}
    hours = {x["h"]: x["n"] for x in sql("select extract(hour from r.created_at at time zone 'Asia/Seoul')::int as h, count(*)::int as n from app.reports r" + w + " group by 1", p)}
    st = {x["k"]: x["n"] for x in sql("select r.status::text as k, count(*)::int as n from app.reports r" + w + " group by 1", p)}
    return {**a, "cats": cats, "hours": hours, "by_status": st}


def _check_metrics(m: dict[str, Any], db: dict[str, Any]) -> list[str]:
    bad = []
    if m["received"] != db["received"]:
        bad.append(f"received {m['received']} != {db['received']}")
    if m["processed"]["num"] != db["processed"]:
        bad.append(f"processed {m['processed']['num']} != {db['processed']}")
    if m["escalated"] != db["escalated"]:
        bad.append("escalated")
    if {c["category"]: c["count"] for c in m["by_category"] if c["count"]} != db["cats"]:
        bad.append(f"by_category {m['by_category']} != {db['cats']}")
    if {h["hour"]: h["count"] for h in m["by_hour"] if h["count"]} != db["hours"]:
        bad.append("by_hour")
    if m["by_status"] != db["by_status"]:
        bad.append(f"by_status {m['by_status']} != {db['by_status']}")
    if sum(c["count"] for c in m["by_category"]) != m["received"] or sum(h["count"] for h in m["by_hour"]) != m["received"]:
        bad.append("합계 불일치(유형별·시간대별 합 != 신고 수)")
    if m["processed"]["den"] != m["received"]:
        bad.append("처리율 분모 != 신고 수")
    return bad


def test_data01_metrics_summary_equals_db(api):
    to = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=1)
    frm = to - timedelta(days=15)
    for syn in (True, False):
        for _ in range(3):
            m = api("ops").get("/api/v1/metrics/summary", params={"from": frm.isoformat(), "to": to.isoformat(), "include_synthetic": str(syn).lower()}).json()
            validate_response("getMetricsSummary", 200, m)
            bad = _check_metrics(m, _metrics_db(frm, to, syn))
            if not bad:
                break
            time.sleep(2)
        assert not bad, f"include_synthetic={syn}: {bad}"


def test_data01_list_vs_metrics_same_population(api):
    """운영 화면 위 '신고 n건'(지표 received)과 목록 '전체'(counts.all)가 같은 대상을 세는지.
    목록은 시험 신고(is_test)·기간 밖도 세고, 지표는 15일·is_test 제외다 → 다르면 화면의 두 숫자가 어긋난다."""
    lst = api("ops").get("/api/v1/reports?limit=1").json()["counts"]["all"]
    m = api("ops").get("/api/v1/metrics/summary").json()["received"]
    test_rows = sql(f"select count(*)::int as n from app.reports r where {BASE} and r.is_test")[0]["n"]
    old = sql(f"select count(*)::int as n from app.reports r where {BASE} and r.created_at < now() - interval '15 days'")[0]["n"]
    assert lst - test_rows - old == m, f"목록 전체 {lst}(시험 {test_rows}, 15일 밖 {old}) vs 지표 {m}"


def test_data02_week_report_equals_db(api):
    kst_today = (datetime.now(UTC) + timedelta(hours=9)).date()
    f, t = kst_today - timedelta(days=6), kst_today
    frm = datetime.combine(f, datetime.min.time(), tzinfo=UTC) - timedelta(hours=9)
    end = datetime.combine(t + timedelta(days=1), datetime.min.time(), tzinfo=UTC) - timedelta(hours=9)
    # API 와 DB 를 읽는 사이에 예약 작업(기한 지난 건 자치구 인계)이나 같은 때 도는 시험이 상태를 바꿀 수 있다
    # (12/17 다른 시험과 동시에 돌릴 때 assigned 4→3, escalated 7→8로 한 건이 옮겨 갔다) → 같은 순간 값이 맞을 때까지 다시 읽는다.
    for _ in range(6):
        r = api("ops").get("/api/v1/metrics/report", params={"from": f.isoformat(), "to": t.isoformat()})
        assert r.status_code == 200
        j = r.json()
        bad = _check_metrics(j["metrics"], _metrics_db(frm, end, True))
        if not bad:
            break
        time.sleep(3)
    assert not bad, bad
    if j["narrative"]:
        # 문장에 나온 숫자는 표에 있는 숫자여야 한다(숫자-항목 짝 대조의 바깥 확인)
        import re

        nums = {int(x) for x in re.findall(r"\d+", j["narrative"])}
        m = j["metrics"]
        known = {m["received"], m["escalated"], m["processed"]["num"], m["processed"]["den"], m["ack_on_time"]["num"], m["ack_on_time"]["den"],
                 m["action_on_time"]["num"], m["action_on_time"]["den"], m["reply_within_24h"]["num"], m["reply_within_24h"]["den"], 7, 24}
        known |= {c["count"] for c in m["by_category"]} | {h["hour"] for h in m["by_hour"]} | {h["count"] for h in m["by_hour"]}
        for a in (m["processed"], m["ack_on_time"], m["action_on_time"], m["reply_within_24h"]):
            if a["den"]:
                # 문장의 정수 %는 화면과 같은 반올림(.5 올림) = (200a+b)//(2b)
                known |= {round(100 * a["num"] / a["den"]), int(100 * a["num"] / a["den"]), (200 * a["num"] + a["den"]) // (2 * a["den"])}
        known |= {f.month, f.day, t.month, t.day, f.year, t.year}
        if m["first_reply_min"]["p50"] is not None:
            known |= {round(m["first_reply_min"]["p50"]), int(m["first_reply_min"]["p50"]), round(m["first_reply_min"]["p90"] or 0)}
            for v in (m["first_reply_min"]["p50"], m["first_reply_min"]["p90"]):  # 'N시간 M분' 표기(분 반올림, .5 올림)
                if v is not None:
                    mins = int(Decimal(repr(v)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
                    known |= {mins // 60, mins % 60}
        unknown = nums - known
        assert not unknown, f"요약 문장에 표에 없는 숫자 {unknown}: {j['narrative']}"


def _round1(x: float) -> float:
    return float(Decimal(repr(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _cells(node: Any) -> list[dict[str, Any]]:
    out = []
    if isinstance(node, dict):
        if "components" in node and "score" in node and "weather_multiplier" in node:
            out.append(node)
        for v in node.values():
            out += _cells(v)
    elif isinstance(node, list):
        for v in node:
            out += _cells(v)
    return out


def test_data03_signal_score_equals_basis(api):
    cfg = sql("select value from app.settings where key = 'signal'")[0]["value"]
    th = (cfg.get("thresholds") or {"yellow": 40, "red": 70})
    checked = 0
    for area in area_ids_db():  # 운영 상권 전부(5곳). 수는 DB에서 읽는다
        j = api("ops").get(f"/api/v1/signals?area={area}").json()
        for c in _cells(j):
            comp = c["components"]
            used = [a for a in ("population", "residential", "noise") if comp[a]["score"] is not None]
            wsum = sum(comp[a]["weight"] for a in used)
            if used:
                assert abs(wsum - 1.0) < 0.011, (c["zone_id"], c["hour"], "가중치 합 != 1")
            raw = sum(comp[a]["weight"] * comp[a]["score"] for a in used)
            want = min(max(_round1(raw * c["weather_multiplier"]["value"]), 0.0), 100.0)
            assert abs(want - c["score"]) <= 0.15, (area, c["zone_id"], c["hour"], want, c["score"])
            lv = "red" if c["score"] >= th["red"] else "yellow" if c["score"] >= th["yellow"] else "green"
            assert lv == c["level"], (area, c["zone_id"], c["hour"], c["score"], c["level"])
            assert f"{c['score']:g}점" in c["reason"], (c["reason"], c["score"])
            checked += 1
    assert checked > 0, "신호 칸이 하나도 없다"


def test_data06_public_status_has_no_text_and_sandbox_excluded(api, qr):
    b = new_report(qr, "비밀 문구 QA-ZETA 가 공개 화면에 나오면 안 돼요")
    s = api(None).get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}")
    assert "QA-ZETA" not in s.text
    n = api(None).get("/api/v1/public/data-sources").json()["synthetic_report_count"]
    assert n == sql("select count(*)::int as n from app.reports where is_synthetic and archived_at is null")[0]["n"]
    sbx = sql("select public_code from app.reports where is_sandbox and archived_at is null")
    codes = {i["public_code"] for i in api("ops").get("/api/v1/reports?limit=200").json()["items"]}
    assert not codes & {x["public_code"] for x in sbx}
    _ = report_id

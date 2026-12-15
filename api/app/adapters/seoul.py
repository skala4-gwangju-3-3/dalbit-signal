"""서울 열린데이터광장 실시간 도시데이터 어댑터.

- 인구(`citydata_ppltn`)와 통합(`citydata`) 두 서비스를 장소 이름으로 부른다.
- 제한 시간 10초. 인증키는 주소에 들어가므로 로그·예외 메시지·오류 코드에 남기지 않는다.
- 파싱 결과는 `app.city_snapshots`(schema.sql §5 주석) 형식의 dict다. 노트북 수집분 적재(collector)도 같은 형식을 쓴다.
"""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

KST = timezone(timedelta(hours=9))
BASE = "http://openapi.seoul.go.kr:8088"
SERVICE = {"ppltn": "citydata_ppltn", "citydata": "citydata"}
TIMEOUT_S = 10.0
CONGEST_LEVELS = ("여유", "보통", "약간 붐빔", "붐빔")


class SeoulError(Exception):
    """외부 호출 실패. `code`만 기록한다(키·주소를 담지 않는다)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def api_key() -> str:
    return os.environ.get("SEOUL_OPENAPI_KEY", "")


def build_url(kind: str, place: str, key: str) -> str:
    return f"{BASE}/{key}/json/{SERVICE[kind]}/1/5/{quote(place, safe='')}"


async def fetch(kind: str, place: str, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """장소 하나의 응답 본문(JSON)을 돌려준다. 실패하면 SeoulError(code)."""
    key = api_key()
    if not key:
        raise SeoulError("no_key")
    url = build_url(kind, place, key)
    own = client is None
    c = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    try:
        r = await c.get(url, timeout=TIMEOUT_S)
    except httpx.TimeoutException:
        raise SeoulError("timeout") from None
    except httpx.HTTPError as e:  # 메시지에 주소(키)가 들어갈 수 있어 종류만 남긴다
        raise SeoulError(f"http_{type(e).__name__}") from None
    finally:
        if own:
            await c.aclose()
    if r.status_code != 200:
        raise SeoulError(f"http_{r.status_code}")
    try:
        body = r.json()
    except ValueError:
        raise SeoulError("bad_json") from None
    if not isinstance(body, dict):
        raise SeoulError("bad_json")
    return body


# ---- 파싱 -------------------------------------------------------------------
def kst_iso(t: datetime) -> str:
    """'2026-12-16T02:00+09:00' (초 없음, 초가 있으면 붙인다)."""
    t = t.astimezone(KST)
    return t.isoformat(timespec="minutes" if t.second == 0 else "seconds")


def parse_kst(text: str) -> datetime:
    """'2026-12-16 01:00' / '202612160200' / ISO → KST aware datetime."""
    s = str(text).strip()
    if len(s) == 12 and s.isdigit():
        return datetime.strptime(s, "%Y%m%d%H%M").replace(tzinfo=KST)
    if "T" in s or "+" in s[10:]:
        d = datetime.fromisoformat(s)
        return d.astimezone(KST) if d.tzinfo else d.replace(tzinfo=KST)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    raise ValueError("time format")


def _int(v: Any) -> int | None:
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _num(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _result_ok(body: dict[str, Any]) -> bool:
    res = body.get("RESULT") or {}
    code = res.get("RESULT.CODE") or res.get("CODE") or res.get("resultCode")
    return code in (None, "INFO-000")


def _live_ppltn(x: dict[str, Any], fetched_at: datetime) -> dict[str, Any]:
    lvl = x.get("AREA_CONGEST_LVL")
    if lvl not in CONGEST_LEVELS:
        raise SeoulError("parse_level")
    fcst: list[dict[str, Any]] = []
    for f in x.get("FCST_PPLTN") or []:
        try:
            fcst.append(
                {
                    "t": kst_iso(parse_kst(f["FCST_TIME"])),
                    "lvl": f["FCST_CONGEST_LVL"],
                    "min": _int(f.get("FCST_PPLTN_MIN")),
                    "max": _int(f.get("FCST_PPLTN_MAX")),
                }
            )
        except (KeyError, ValueError):
            continue
    try:
        data_time = parse_kst(x["PPLTN_TIME"])
    except (KeyError, ValueError):
        raise SeoulError("parse_time") from None
    return {
        "fetched_at": fetched_at,
        "data_time": data_time,
        "congest_lvl": lvl,
        "ppltn_min": _int(x.get("AREA_PPLTN_MIN")),
        "ppltn_max": _int(x.get("AREA_PPLTN_MAX")),
        "resnt_rate": _num(x.get("RESNT_PPLTN_RATE")),
        "fcst": fcst,
        "weather": None,
    }


def parse_ppltn(body: dict[str, Any], fetched_at: datetime) -> dict[str, Any]:
    """`SeoulRtd.citydata_ppltn[0]` → 스냅샷 dict(kind='ppltn')."""
    if not _result_ok(body):
        raise SeoulError("api_result")
    rows = body.get("SeoulRtd.citydata_ppltn")
    if not rows:
        raise SeoulError("parse_empty")
    return _live_ppltn(rows[0], fetched_at)


def _weather(w: dict[str, Any]) -> dict[str, Any]:
    fc: list[dict[str, Any]] = []
    for f in w.get("FCST24HOURS") or []:
        try:
            fc.append(
                {
                    "dt": kst_iso(parse_kst(f["FCST_DT"])),
                    "temp": _num(f.get("TEMP")),
                    "rain_chance": _int(f.get("RAIN_CHANCE")),
                    "precpt_type": f.get("PRECPT_TYPE"),
                    "sky": f.get("SKY_STTS"),
                }
            )
        except (KeyError, ValueError):
            continue
    try:
        wt: str | None = kst_iso(parse_kst(w["WEATHER_TIME"]))
    except (KeyError, ValueError):
        wt = None
    return {"time": wt, "temp": _num(w.get("TEMP")), "precpt_type": w.get("PRECPT_TYPE"), "pcp_msg": w.get("PCP_MSG"), "fcst24": fc}


def parse_citydata(body: dict[str, Any], fetched_at: datetime) -> dict[str, Any]:
    """`CITYDATA.LIVE_PPLTN_STTS[0]`·`CITYDATA.WEATHER_STTS[0]` → 스냅샷 dict(kind='citydata')."""
    if not _result_ok(body):
        raise SeoulError("api_result")
    c = body.get("CITYDATA")
    if not isinstance(c, dict):
        raise SeoulError("parse_empty")
    live = c.get("LIVE_PPLTN_STTS")
    if not live:
        raise SeoulError("parse_empty")
    snap = _live_ppltn(live[0], fetched_at)
    w = c.get("WEATHER_STTS")
    if w:
        snap["weather"] = _weather(w[0])
    return snap


def parse(kind: str, body: dict[str, Any], fetched_at: datetime | None = None) -> dict[str, Any]:
    at = fetched_at or datetime.now(UTC)
    return parse_ppltn(body, at) if kind == "ppltn" else parse_citydata(body, at)

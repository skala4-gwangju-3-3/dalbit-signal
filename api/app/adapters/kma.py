"""기상청 단기예보(getVilageFcst) 어댑터(S4). 키가 없거나 실패해도 호출한 쪽이 계속 간다.

- 격자 nx·ny는 위경도에서 람베르트 정각원추 변환식으로 계산한다(기상청 DFS 격자 정의).
- 키(KMA_SERVICE_KEY)는 로그·예외·반환값에 남기지 않는다.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote

import httpx

KST = timezone(timedelta(hours=9))
URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
TIMEOUT_S = 10.0
BASE_HOURS = (2, 5, 8, 11, 14, 17, 20, 23)  # 발표 시각(하루 8회)

# DFS 격자 정의(기상청 단기예보 격자 변환 공식의 상수)
_RE = 6371.00877  # 지구 반경 km
_GRID = 5.0  # 격자 간격 km
_SLAT1, _SLAT2 = 30.0, 60.0  # 표준 위도
_OLON, _OLAT = 126.0, 38.0  # 기준점 경도·위도
_XO, _YO = 43, 136  # 기준점 격자 좌표


class KmaError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    """위도·경도 → 기상청 격자(nx, ny). 서울시청(37.5663, 126.9779) → (60, 127)."""
    d = math.pi / 180.0
    re = _RE / _GRID
    slat1, slat2, olon, olat = _SLAT1 * d, _SLAT2 * d, _OLON * d, _OLAT * d
    sn = math.tan(math.pi * 0.25 + slat2 * 0.5) / math.tan(math.pi * 0.25 + slat1 * 0.5)
    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1 * 0.5)
    sf = math.pow(sf, sn) * math.cos(slat1) / sn
    ro = math.tan(math.pi * 0.25 + olat * 0.5)
    ro = re * sf / math.pow(ro, sn)
    ra = math.tan(math.pi * 0.25 + lat * d * 0.5)
    ra = re * sf / math.pow(ra, sn)
    theta = lon * d - olon
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn
    x = math.floor(ra * math.sin(theta) + _XO + 0.5)
    y = math.floor(ro - ra * math.cos(theta) + _YO + 0.5)
    return int(x), int(y)


def service_key() -> str:
    return os.environ.get("KMA_SERVICE_KEY", "")


def base_datetime(now: datetime) -> tuple[str, str]:
    """가장 최근 발표분(발표 10분 뒤부터 조회 가능) → (base_date, base_time)."""
    t = now.astimezone(KST) - timedelta(minutes=10)
    for h in reversed(BASE_HOURS):
        if t.hour >= h:
            return t.strftime("%Y%m%d"), f"{h:02d}00"
    prev = t - timedelta(days=1)
    return prev.strftime("%Y%m%d"), "2300"


def parse_items(body: dict[str, Any]) -> list[dict[str, Any]]:
    """응답 본문 → 시각별 {dt, temp, pop, pty, sky}. 실패하면 KmaError."""
    try:
        resp = body["response"]
        code = resp["header"]["resultCode"]
        if code != "00":
            raise KmaError(f"result_{code}")
        items = resp["body"]["items"]["item"]
    except (KeyError, TypeError):
        raise KmaError("parse") from None
    by_time: dict[str, dict[str, Any]] = {}
    for it in items:
        try:
            key = f"{it['fcstDate']}{it['fcstTime']}"
            cat, val = it["category"], it["fcstValue"]
        except (KeyError, TypeError):
            continue
        row = by_time.setdefault(key, {"dt": datetime.strptime(key, "%Y%m%d%H%M").replace(tzinfo=KST)})
        if cat == "TMP":
            row["temp"] = float(val)
        elif cat == "POP":
            row["pop"] = int(float(val))
        elif cat == "PTY":
            row["pty"] = int(float(val))
        elif cat == "SKY":
            row["sky"] = int(float(val))
    return [by_time[k] for k in sorted(by_time)]


async def fetch_forecast(nx: int, ny: int, now: datetime, client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
    key = service_key()
    if not key:
        raise KmaError("no_key")
    base_date, base_time = base_datetime(now)
    params = {
        "serviceKey": unquote(key),  # 이미 인코딩된 키가 와도 이중 인코딩되지 않게
        "pageNo": "1",
        "numOfRows": "300",
        "dataType": "JSON",
        "base_date": base_date,
        "base_time": base_time,
        "nx": str(nx),
        "ny": str(ny),
    }
    own = client is None
    c = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    try:
        r = await c.get(URL, params=params, timeout=TIMEOUT_S)
    except httpx.TimeoutException:
        raise KmaError("timeout") from None
    except httpx.HTTPError as e:  # 메시지에 주소(키)가 들어갈 수 있다
        raise KmaError(f"http_{type(e).__name__}") from None
    finally:
        if own:
            await c.aclose()
    if r.status_code != 200:
        raise KmaError(f"http_{r.status_code}")
    try:
        body = r.json()
    except ValueError:
        # 키 오류 등은 XML로 온다
        raise KmaError("bad_json") from None
    return parse_items(body)

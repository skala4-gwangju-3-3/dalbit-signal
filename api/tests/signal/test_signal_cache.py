"""감사 트리아지 (a) L15: 읽을 때 다시 계산하는 길은 (구역·밤·run) 10초 캐시. DB 없이 가짜 입력으로 센다."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from app.domain.signal import engine, inputs, service, store
from app.domain.signal.engine import KST
from app.domain.signal.rule_v1 import WhatIf, merged_cfg

DAY = date(2026, 12, 20)
NOW = datetime(2026, 12, 20, 22, 0, tzinfo=KST)


class _Spy:
    def __init__(self, monkeypatch):
        self.computed = 0
        self.t = 1000.0

        async def read_cells(conn, area, day, run):
            return []  # 저장된 칸이 없다 → 읽는 길에서 다시 계산

        async def load_inputs(conn, areas, cfg):
            return type("Inp", (), {"areas": {}})()

        async def parts(conn, area):
            return {"last_fetched_at": None, "data_time": None, "fail_streak": 0, "source": None}

        def compute(inp, areas, day, wi=None):
            self.computed += 1
            return [{"hour": 22, "zone_id": "Z", "level": "보통"}]

        monkeypatch.setattr(store, "read_cells", read_cells)
        monkeypatch.setattr(inputs, "load_inputs", load_inputs)
        monkeypatch.setattr(inputs, "load_freshness_parts", parts)
        monkeypatch.setattr(engine, "compute_cells", compute)
        import time as _time
        from types import SimpleNamespace

        monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: self.t, perf_counter=_time.perf_counter))  # 전역 time 은 건드리지 않는다
        service.clear_live_cache()


@pytest.mark.asyncio
async def test_signal_recompute_cached_10s(monkeypatch):
    spy = _Spy(monkeypatch)
    cfg = merged_cfg(None)
    a, *_ = await service._cells_for(None, "kondae", DAY, "live", WhatIf(), cfg, NOW)
    b, *_ = await service._cells_for(None, "kondae", DAY, "live", WhatIf(), cfg, NOW)
    assert spy.computed == 1 and a == b
    b[0]["level"] = "붐빔"  # 돌려받은 것을 고쳐도 캐시는 그대로(복사본)
    c, *_ = await service._cells_for(None, "kondae", DAY, "live", WhatIf(), cfg, NOW)
    assert spy.computed == 1 and c[0]["level"] == "보통"
    await service._cells_for(None, "seongsu-cafe", DAY, "live", WhatIf(), cfg, NOW)  # 다른 구역은 따로
    assert spy.computed == 2
    spy.t += 10.5  # 10초가 지나면 다시 계산
    await service._cells_for(None, "kondae", DAY, "live", WhatIf(), cfg, NOW)
    assert spy.computed == 3


@pytest.mark.asyncio
async def test_what_if_is_never_cached(monkeypatch):
    spy = _Spy(monkeypatch)
    cfg = merged_cfg(None)
    wi = WhatIf(congest="붐빔")
    await service._cells_for(None, "kondae", DAY, "live", wi, cfg, NOW)
    await service._cells_for(None, "kondae", DAY, "live", wi, cfg, NOW)
    assert spy.computed == 2

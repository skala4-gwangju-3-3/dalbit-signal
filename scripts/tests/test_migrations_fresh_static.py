"""V1-08: check_migrations_fresh.sh 의 롤백 단언 이음새를 정적으로 본다(도커 없이). 실행 확인은 스크립트 자체가 한다."""
from __future__ import annotations

import re

from conftest import ROOT

SRC = (ROOT / "scripts" / "check_migrations_fresh.sh").read_text(encoding="utf-8")


def test_tg_touch_is_fingerprinted_and_checked_after_0108_down() -> None:
    fns = re.search(r'^FNS="([^"]*)"', SRC, re.M)
    assert fns and "tg_touch()" in fns.group(1).split()
    block = SRC.split("0108_*)", 1)[1].split("0107_*)", 1)[0]
    assert '"tg_touch()"' in block and "changed" in block


def test_purge_ephemeral_is_compared_with_the_previous_step_not_the_pre_rollback_one() -> None:
    block = SRC.split("0108_*)", 1)[1].split("0107_*)", 1)[0]
    assert 'changed "purge_ephemeral()"' not in block  # 0109 롤백 뒤라 항상 참인 단언
    assert "PE_AFTER_0109_DOWN" in block and "PE_AFTER_0109_DOWN=" in SRC.split("0109_*)", 1)[1].split("0108_*)", 1)[0]

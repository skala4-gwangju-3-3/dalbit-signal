"""W1-04: 시민 화면의 409 번역(접수 중지·만족도)은 서버 문구를 정규식으로 알아본다. 서버 문구·화면 정규식·목 계약이 같이 움직이는지 본다."""
from __future__ import annotations

import json
import re

from conftest import ROOT

SERVER = (ROOT / "api/app/routers/public_reports.py").read_text(encoding="utf-8")
UI = (ROOT / "web/src/components/ui/index.tsx").read_text(encoding="utf-8")


def _server_409(code: str = "CONFLICT_STATE") -> list[str]:
    return re.findall(r'ApiError\(409,\s*"' + code + r'",\s*"([^"]+)"\)', SERVER)


def _ui_regex(after: str) -> str:
    found = [x for x in re.findall(r"/([^/\n]+)/\.test\(" + re.escape(after), UI) if x != "[가-힣]"]  # '한글이 있나' 검사는 뺀다
    assert len(found) == 1, f"ui/index.tsx 에서 {after} 를 검사하는 문구 정규식이 하나가 아니다: {found}"
    return found[0]


def test_closed_zone_and_satisfaction_phrases_match_server_ui_and_mock_contract():
    msgs = _server_409()
    closed_rx, reply_rx = _ui_regex("e.info.message"), _ui_regex("said")
    closed = [m for m in msgs if re.search(closed_rx, m)]
    reply = [m for m in msgs if re.search(reply_rx, m)]
    assert len(closed) == 1 and "민원을 받지 않" in closed[0], f"서버에 접수 중지 문구가 없거나 정규식과 안 맞는다: {msgs}"
    assert len(reply) == 1 and "회신이 온 뒤" in reply[0], f"서버에 만족도 문구가 없거나 정규식과 안 맞는다: {msgs}"
    assert closed != reply  # 두 정규식이 서로의 문구를 잡지 않는다
    mock = json.loads((ROOT / "contracts/mock/error_409_closed.json").read_text(encoding="utf-8"))
    assert mock["code"] == "CONFLICT_STATE" and mock["message"] == closed[0], "목 계약의 문구가 서버 문구와 다르다"

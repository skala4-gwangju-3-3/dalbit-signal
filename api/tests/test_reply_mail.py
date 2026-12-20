"""회신 메일: 주소 검사 · 메일 글 · SMTP 발송(가짜 서버) · 접수·회신 승인·지자체 이관 대기 · 재시도 · 주소 삭제.

DB 시험은 로컬 DB 에서만 돈다(DATABASE_URL 이 127.0.0.1·localhost 이고 0100 이 적용된 DB). 운영 DB 로는 돌지 않는다.
실제 주소로는 보내지 않는다: conftest 가 MAIL_DRY_RUN=1 을 켜고, 발송 시험은 이 파일의 가짜 SMTP 서버로만 한다.
"""
from __future__ import annotations

import json
import os
import socketserver
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from email import message_from_bytes
from email.message import EmailMessage
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.core import appsettings, db
from app.core.auth import Principal
from app.core.http import status_token
from app.domain.mail import service as mail
from app.main import app
from app.routers import staff_reports
from tests.contract import validate_response

ADDR = "resident@example.com"  # 예약된 시험 도메인(RFC 2606). 실제로 보내지 않는다
SENDER = "sender@example.com"


# ---- DB 없이 ------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("a@b.co", True), ("  kim.minwon+1@example.com  ", True), ("", False), (None, False), ("abc", False), ("a@b", False),
        ("a b@c.com", False), ("a@b.c", False), ("a@@b.com", False), ("a@b.com\nBcc: x@y.com", False), ("x" * 250 + "@b.com", False),
        ("민원@example.com", False), ("a,b@example.com", False), ('"a"@example.com', False), ("a(b)@example.com", False),
        ("=?utf-8?q?a=0Ab?=@example.com", False), ("a@b..com", False), ("a@-.c", False), ("kim_minwon%x@mail.example.co.kr", True),
    ],
)
def test_clean_email(value, ok):
    out = mail.clean_email(value)
    assert (out is not None) is ok
    if ok:
        assert out == value.strip()


def test_same_address_rule_in_api_db_and_web():
    """주소 검사식은 API·DB 제약·웹이 글자 하나까지 같아야 한다(한 곳만 느슨하면 저장은 되는데 메일을 못 만드는 주소가 생긴다)."""
    root = Path(__file__).resolve().parents[2]
    pat = mail.EMAIL_RE.pattern
    assert f"email ~ '{pat}'" in (root / "supabase/migrations/0100_reply_email.sql").read_text(encoding="utf-8")
    # 0101: 0100 을 처음 판으로 적용한 DB 의 제약도 같은 식으로 바꾼다
    assert f"'{pat}'" in (root / "supabase/migrations/0101_reply_email_fix.sql").read_text(encoding="utf-8")
    assert f"const EMAIL = /{pat}/;" in (root / "web/src/lib/reply-email.ts").read_text(encoding="utf-8")
    # 받아 주는 주소는 모두 메일 머리줄에 그대로 실린다(갈라지거나 예외가 나지 않는다)
    for addr in ("a@b.co", "kim.minwon+1@example.com", "A_b%c-d@x-y.example.kr"):
        assert mail.build({**_row("received"), "email": addr}, SENDER)["To"] == addr


def _row(kind: str, lang: str = "ko", reply: str | None = None) -> dict:
    return {
        "id": 1, "kind": kind, "attempts": 1, "email": ADDR, "public_code": "SS2-7K3M", "lang": lang,
        "reply_due_at": datetime(2026, 12, 19, 16, 40, tzinfo=UTC), "zone_name": "성수카페거리 2구역", "reply_text": reply,
    }


def _parts(msg: EmailMessage) -> tuple[str, str]:
    return msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()


@pytest.mark.parametrize("lang", ["ko", "en", "zh", "ja"])
@pytest.mark.parametrize("kind", ["received", "progress", "final", "escalated"])
def test_build_every_kind_and_language(kind, lang):
    reply = "가게에 안내했어요 <b>&</b>" if kind in ("progress", "final") else None
    msg = mail.build(_row(kind, lang, reply), SENDER)
    text, html_ = _parts(msg)
    link = f"https://dalbit-signal.vercel.app/s/SS2-7K3M?t={status_token('SS2-7K3M')}"
    assert msg["To"] == ADDR and SENDER in msg["From"] and "SS2-7K3M" in msg["Subject"]
    assert msg["Auto-Submitted"] == "auto-generated"
    for body in (text, html_):
        assert "SS2-7K3M" in body and "성수카페거리 2구역" in body and "112" in body and "120" in body
    assert link in text and link.replace("&", "&amp;") in html_
    if reply:
        assert reply in text and "가게에 안내했어요 &lt;b&gt;&amp;&lt;/b&gt;" in html_ and "<b>&</b>" not in html_  # 회신 글은 그대로 넣되 HTML 은 풀어 쓴다
    assert "{due}" not in text and "{due}" not in html_
    if kind == "received":
        assert "01:40" in text  # 회신 기한은 한국 시각으로


def test_build_ko_wording_follows_glossary():
    for kind in ("received", "progress", "final", "escalated"):
        msg = mail.build(_row(kind, "ko", "확인했어요"), SENDER)
        text, _ = _parts(msg)
        whole = str(msg["Subject"]) + text
        for banned in ("신고", "주민", "당번", "자치구", "법정", "의무"):
            assert banned not in whole, (kind, banned)
        assert "정식 민원이 아니에요" in text
    assert "공식 민원 접수는 아니에요" in _parts(mail.build(_row("escalated"), SENDER))[0]
    assert "reply_text" not in _parts(mail.build(_row("received", reply="보이면 안 됨"), SENDER))[0]
    assert "보이면 안 됨" not in _parts(mail.build(_row("received", reply="보이면 안 됨"), SENDER))[0]


def test_smtp_conf_and_switch(monkeypatch):
    monkeypatch.delenv("MAIL_SMTP_USER", raising=False)
    monkeypatch.delenv("MAIL_SMTP_PASSWORD", raising=False)
    assert mail.smtp_conf() is None
    monkeypatch.delenv("MAIL_SMTP_HOST", raising=False)
    monkeypatch.delenv("MAIL_SMTP_PORT", raising=False)
    monkeypatch.delenv("MAIL_FROM", raising=False)
    monkeypatch.setenv("MAIL_SMTP_USER", SENDER)
    monkeypatch.setenv("MAIL_SMTP_PASSWORD", " app-password\n")
    assert mail.smtp_conf() == ("smtp.gmail.com", 465, SENDER, "app-password", SENDER)
    monkeypatch.setenv("MAIL_SMTP_HOST", "smtp.naver.com")
    monkeypatch.setenv("MAIL_SMTP_USER", "sender")  # 로그인 아이디가 주소 꼴이 아니면 보내는 주소를 따로 줘야 한다
    assert mail.smtp_conf() is None
    monkeypatch.setenv("MAIL_FROM", "sender@naver.com")
    assert mail.smtp_conf() == ("smtp.naver.com", 465, "sender", "app-password", "sender@naver.com")
    monkeypatch.setenv("MAIL_SMTP_PORT", "x")
    assert mail.smtp_conf() is None


class _FakeSMTP(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        def w(s: str) -> None:
            self.wfile.write(s.encode() + b"\r\n")

        w("220 fake ESMTP")
        rcpt: list[str] = []
        buf: list[bytes] = []
        in_data = False
        while True:
            line = self.rfile.readline()
            if not line:
                break
            if in_data:
                if line.rstrip(b"\r\n") == b".":
                    self.server.box.append({"to": list(rcpt), "data": b"".join(buf)})  # type: ignore[attr-defined]
                    rcpt, buf, in_data = [], [], False
                    w("250 queued")
                else:
                    buf.append(line)
                continue
            cmd = line.decode().strip()
            up = cmd.upper()
            if up.startswith("EHLO"):
                self.wfile.write(b"250-fake\r\n250-AUTH PLAIN LOGIN\r\n250 8BITMIME\r\n")
            elif up.startswith("AUTH"):
                self.server.auth.append(cmd)  # type: ignore[attr-defined]
                w("235 ok" if self.server.accept_auth else "535 bad credentials")  # type: ignore[attr-defined]
            elif up.startswith("MAIL FROM"):
                w("250 ok")
            elif up.startswith("RCPT TO"):
                rcpt.append(cmd[8:].strip())
                w("250 ok")
            elif up == "DATA":
                in_data = True
                w("354 go")
            elif up == "QUIT":
                w("221 bye")
                break
            else:
                w("250 ok")


@pytest.fixture
def smtp_server(monkeypatch) -> Iterator[socketserver.TCPServer]:
    """실제 smtplib 길을 그대로 지나는 로컬 가짜 서버(평문, 로그인 받음). 받은 메일은 server.box 에 쌓인다."""
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _FakeSMTP)
    srv.box, srv.auth, srv.accept_auth = [], [], True  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("MAIL_DRY_RUN", "0")
    monkeypatch.setenv("MAIL_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("MAIL_SMTP_PORT", str(srv.server_address[1]))
    monkeypatch.setenv("MAIL_SMTP_USER", SENDER)
    monkeypatch.setenv("MAIL_SMTP_PASSWORD", "app-password")
    yield srv
    srv.shutdown()
    srv.server_close()


def _plain_conf(srv):
    """평문 가짜 서버용 설정 튜플. smtp_conf() 는 465·587 만 받으므로(L32) 시험에서는 직접 만든다."""
    return ("127.0.0.1", srv.server_address[1], SENDER, "app-password", SENDER)


def test_smtp_send_through_fake_server(smtp_server):
    conf = _plain_conf(smtp_server)
    msgs = [mail.build(_row("final", "ko", "가게에 안내했고 소리를 줄였어요."), SENDER), mail.build(_row("received", "en"), SENDER)]
    assert mail._smtp_send(msgs, conf, None) == [None, None]
    assert len(smtp_server.box) == 2 and len(smtp_server.auth) == 1  # 한 연결·한 번 로그인으로 두 통
    got = message_from_bytes(smtp_server.box[0]["data"])
    assert smtp_server.box[0]["to"] == [f"<{ADDR}>"]
    assert got["To"] == ADDR and "SS2-7K3M" in str(got["Subject"])
    plain = next(p for p in got.walk() if p.get_content_type() == "text/plain").get_payload(decode=True).decode()
    assert "가게에 안내했고 소리를 줄였어요." in plain and "/s/SS2-7K3M?t=" in plain


def test_smtp_send_reports_errors_without_raising(smtp_server, monkeypatch):
    conf = _plain_conf(smtp_server)
    smtp_server.accept_auth = False
    assert mail._smtp_send([mail.build(_row("received"), SENDER)], conf, None) == ["SMTPAuthenticationError"]
    assert mail._smtp_send([mail.build(_row("received"), SENDER)] * 2, ("127.0.0.1", 1, SENDER, "app-password", SENDER), None) == ["ConnectionRefusedError"] * 2
    assert smtp_server.box == []


# ---- 로컬 DB ------------------------------------------------------------------
DSN = os.environ.get("DATABASE_URL", "")
local_db = pytest.mark.skipif(
    not any(h in DSN for h in ("127.0.0.1", "localhost")),
    reason="로컬 DB(DATABASE_URL=…127.0.0.1…, 0100 적용)가 있을 때만. 운영 DB 로는 돌지 않는다",
)


def _features(c: psycopg.Connection, on: bool) -> None:
    c.execute("update app.settings set value = jsonb_set(value, '{reply_email}', %s::jsonb) where key = 'features'", (json.dumps(on),))
    appsettings.invalidate()


@pytest.fixture
def conn(monkeypatch) -> Iterator[psycopg.Connection]:
    """회신 메일을 켠 로컬 DB. 끝나면 끄고, 이 시험이 만든 민원은 보관 처리·주소는 지운다."""
    monkeypatch.setenv("MAIL_SMTP_USER", SENDER)
    monkeypatch.setenv("MAIL_SMTP_PASSWORD", "app-password")
    with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as c:
        started = c.execute("select now() as t").fetchone()["t"]
        # 하루 발송 상한(300)은 mail_outbox 의 지난 하루 done·sending 행 수로 센다. 같은 DB 에서 시험을 반복하면 행이 쌓여 상한에 닿으므로,
        # 이 시험이 쓸 방(300통)을 지금 쌓인 수 위에 얹는다. 상한을 직접 다루는 시험은 자기 안에서 다시 정한다.
        used = c.execute(
            "select count(*) as n from app.mail_outbox where (state = 'done' and sent_at > now() - interval '1 day') "
            "or (state = 'sending' and claimed_at > now() - interval '1 day')"
        ).fetchone()["n"]
        monkeypatch.setattr(mail, "DAILY_SEND_CAP", used + 300)
        c.execute("delete from app.rate_limits where key like 'mail%%' or key like 'newdev%%'")  # 시험은 모두 같은 IP(testclient)라 IP 메일 한도가 쌓인다
        _features(c, True)
        yield c
        _features(c, False)
        c.execute("update app.mail_outbox set state = 'skipped' where state = 'sending' and claimed_at >= %s", (started,))  # 되돌리지 않은 '보내는 중' 행이 하루 상한에 남지 않게
        c.execute("delete from app.report_contacts where consent_at >= %s", (started,))
        c.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where created_at >= %s", (started,))
        c.execute("delete from app.rate_limits where key like 'mail%%' or key like 'newdev%%'")


@pytest.fixture
def sent(monkeypatch) -> list[EmailMessage]:
    """보낸 메일을 모은다(네트워크 없음). sent.fail 에 오류 이름을 넣으면 그 뒤로는 실패한다."""

    class Box(list):
        fail: str | None = None

    box = Box()

    def fake(msgs, conf, deadline):  # noqa: ANN001, ARG001
        if box.fail:
            return [box.fail] * len(msgs)
        box.extend(msgs)
        return [None] * len(msgs)

    monkeypatch.setattr(mail, "_smtp_send", fake)
    monkeypatch.setattr(mail, "_pause_until", 0.0)
    return box


def _post(zone_qr: str, text: str, **extra):
    with TestClient(app) as c:  # 새 클라이언트 = 새 기기(쿠키 없음)
        return c.post(
            "/api/v1/public/reports", json={"qr_token": zone_qr, "text": text, "lang": "ko", **extra},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )


def _qr(c: psycopg.Connection) -> str:
    return c.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()["qr_token"]


def _outbox(c: psycopg.Connection, rid) -> list[tuple[str, str | None]]:
    return [(r["kind"], r["state"]) for r in c.execute("select kind, state from app.mail_outbox where report_id = %s order by id", (rid,)).fetchall()]


def _rid(c: psycopg.Connection, code: str):
    return c.execute("select id from app.reports where public_code = %s", (code,)).fetchone()["id"]


@local_db
def test_intake_saves_address_apart_and_sends_receipt(conn, sent):
    r = _post(_qr(conn), "[QA시험] 회신 메일 접수", reply_email=f"  {ADDR} ", reply_email_consent=True)
    assert r.status_code == 201, r.text
    body = r.json()
    validate_response("createReport", 201, body)
    assert body["reply_mail"] is True and ADDR not in r.text
    rid = _rid(conn, body["public_code"])
    c = conn.execute("select email, purge_at - consent_at as keep from app.report_contacts where report_id = %s", (rid,)).fetchone()
    assert c["email"] == ADDR and c["keep"].days == 30
    assert _outbox(conn, rid) == [("received", "done")]
    assert len(sent) == 1 and sent[0]["To"] == ADDR and body["status_path"] in _parts(sent[0])[0]
    # 주소는 별도 표에만: 민원 행·사건 기록·공개 조회 어디에도 없다
    assert ADDR not in json.dumps(conn.execute("select to_jsonb(r) as j from app.reports r where id = %s", (rid,)).fetchone()["j"], ensure_ascii=False)
    assert ADDR not in json.dumps([e["detail"] for e in conn.execute("select detail from app.report_events where report_id = %s", (rid,)).fetchall()])
    with TestClient(app) as cl:
        pub = cl.get(f"/api/v1/public/reports/{body['public_code']}", params={"t": body["status_token"]})
        cfg = cl.get("/api/v1/public/config").json()
        src = cl.get("/api/v1/public/data-sources").json()
    assert pub.status_code == 200 and ADDR not in pub.text
    # 개인정보 안내: 이메일을 받는다고 밝히고 '연락처는 받지 않습니다'는 내린다
    assert any("이메일" in x and "7일" in x for x in src["stored"]) and not any("연락처는 별도로" in x for x in src["not_stored"])
    validate_response("getDataSources", 200, src)
    validate_response("getPublicReport", 200, pub.json())
    assert cfg["features"]["reply_email"] is True
    validate_response("getPublicConfig", 200, cfg)


@local_db
def test_intake_rejects_bad_address_or_missing_consent(conn, sent):
    before = conn.execute("select count(*) as n from app.reports").fetchone()["n"]
    r = _post(_qr(conn), "[QA시험] 회신 메일 동의 없음", reply_email=ADDR)
    assert r.status_code == 422 and r.json()["fields"][0]["field"] == "reply_email_consent"
    r = _post(_qr(conn), "[QA시험] 회신 메일 틀린 주소", reply_email="abc@", reply_email_consent=True)
    assert r.status_code == 422 and r.json()["fields"][0]["field"] == "reply_email"
    assert conn.execute("select count(*) as n from app.reports").fetchone()["n"] == before and not sent
    # 이메일을 안 적으면(빈 칸 포함) 예전과 같은 응답
    r = _post(_qr(conn), "[QA시험] 회신 메일 없이", reply_email="  ")
    assert r.status_code == 201 and "reply_mail" not in r.json() and not sent
    assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (_rid(conn, r.json()["public_code"]),)).fetchone()["n"] == 0


@local_db
def test_resend_with_same_key_adds_address_once(conn, sent):
    """첫 응답을 못 받은 민원인이 이메일을 적어 같은 키로 다시 보내면 같은 민원에 주소만 더한다. 또 보내도 메일은 한 통."""
    key = {"Idempotency-Key": str(uuid.uuid4())}
    base = {"qr_token": _qr(conn), "text": "[QA시험] 회신 메일 다시 보내기", "lang": "ko"}
    with TestClient(app) as cl:
        first = cl.post("/api/v1/public/reports", json=base, headers=key)
        again = [cl.post("/api/v1/public/reports", json={**base, "reply_email": ADDR, "reply_email_consent": True}, headers=key) for _ in range(2)]
    assert first.status_code == 201 and "reply_mail" not in first.json()
    assert [r.status_code for r in again] == [200, 200] and all(r.json()["reply_mail"] is True for r in again)
    assert {r.json()["public_code"] for r in again} == {first.json()["public_code"]}
    rid = _rid(conn, first.json()["public_code"])
    assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (rid,)).fetchone()["n"] == 1
    assert _outbox(conn, rid) == [("received", "done")] and len(sent) == 1
    # 이메일 없이 또 보내도 접수증은 사실대로(주소가 있으니 메일이 간다). 주소를 고쳐 보내면 뒤 메일은 고친 주소로 간다
    with TestClient(app) as cl:
        assert cl.post("/api/v1/public/reports", json=base, headers=key).json()["reply_mail"] is True
        cl.post("/api/v1/public/reports", json={**base, "reply_email": "fixed@example.com", "reply_email_consent": True}, headers=key)
    assert conn.execute("select email from app.report_contacts where report_id = %s", (rid,)).fetchone()["email"] == "fixed@example.com"


@local_db
def test_resend_does_not_bring_back_a_purged_address(conn, sent):
    """지워진 주소는 같은 키로 다시 보내도 되살아나지 않는다(숨긴 민원·접수 30일 지난 민원). 지우는 날은 처음 접수한 때부터 센다."""
    key = {"Idempotency-Key": str(uuid.uuid4())}
    body = {"qr_token": _qr(conn), "text": "[QA시험] 지운 주소 되살리기", "lang": "ko", "reply_email": ADDR, "reply_email_consent": True}
    with TestClient(app) as cl:
        rid = _rid(conn, cl.post("/api/v1/public/reports", json=body, headers=key).json()["public_code"])
        n = "select count(*) as n from app.report_contacts where report_id = %s"
        # 접수 10일 뒤 다시 보냄: 주소는 남아 있고 지우는 날은 접수 30일 그대로(다시 30일이 되지 않는다)
        conn.execute("delete from app.report_contacts where report_id = %s", (rid,))
        conn.execute("update app.reports set created_at = now() - interval '10 days' where id = %s", (rid,))
        assert cl.post("/api/v1/public/reports", json=body, headers=key).json().get("reply_mail") is True
        left = conn.execute("select purge_at - now() as d from app.report_contacts where report_id = %s", (rid,)).fetchone()["d"]
        assert 19 <= left.days <= 20
        # 접수 31일 뒤: 다시 넣지 않는다
        conn.execute("delete from app.report_contacts where report_id = %s", (rid,))
        conn.execute("update app.reports set created_at = now() - interval '31 days' where id = %s", (rid,))
        r = cl.post("/api/v1/public/reports", json=body, headers=key)
        assert r.status_code == 200 and "reply_mail" not in r.json() and conn.execute(n, (rid,)).fetchone()["n"] == 0
        # 숨긴 민원: 다시 넣지 않는다
        conn.execute("update app.reports set created_at = now(), status = 'hidden', hidden_at = now() where id = %s", (rid,))
        r = cl.post("/api/v1/public/reports", json=body, headers=key)
        assert r.status_code == 200 and "reply_mail" not in r.json() and conn.execute(n, (rid,)).fetchone()["n"] == 0


@local_db
def test_switch_off_keeps_old_flow(conn, sent):
    _features(conn, False)
    r = _post(_qr(conn), "[QA시험] 회신 메일 꺼짐", reply_email=ADDR, reply_email_consent=True)
    assert r.status_code == 201 and "reply_mail" not in r.json()
    validate_response("createReport", 201, r.json())
    rid = _rid(conn, r.json()["public_code"])
    assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (rid,)).fetchone()["n"] == 0
    assert _outbox(conn, rid) == [] and not sent
    with TestClient(app) as cl:
        assert cl.get("/api/v1/public/config").json()["features"]["reply_email"] is False
        src = cl.get("/api/v1/public/data-sources").json()
        assert not any("이메일(적은 분만)" in x for x in src["stored"]) and any("연락처는 별도로" in x for x in src["not_stored"])
    # 스위치만 켜고 SMTP 환경 변수가 없으면 화면에 이메일 칸을 보이지 않는다
    _features(conn, True)
    os.environ.pop("MAIL_SMTP_PASSWORD")
    with TestClient(app) as cl:
        assert cl.get("/api/v1/public/config").json()["features"]["reply_email"] is False
    r = _post(_qr(conn), "[QA시험] 회신 메일 환경 변수 없음", reply_email=ADDR, reply_email_consent=True)
    assert r.status_code == 201 and "reply_mail" not in r.json()


@local_db
def test_same_address_daily_limit(conn, sent):
    addr = f"limit-{uuid.uuid4().hex[:8]}@example.com"
    res = [_post(_qr(conn), f"[QA시험] 회신 메일 한도 {i}", reply_email=addr, reply_email_consent=True) for i in range(mail.EMAIL_DAILY_LIMIT + 1)]
    # 한도를 넘어도 민원은 받는다. 메일만 보내지 않고 접수증에도 메일 안내를 싣지 않는다(남이 그 주소를 먼저 채워도 진짜 민원이 막히지 않게)
    assert [r.status_code for r in res] == [201] * (mail.EMAIL_DAILY_LIMIT + 1)
    assert [r.json().get("reply_mail", False) for r in res] == [True] * mail.EMAIL_DAILY_LIMIT + [False]
    assert len(sent) == mail.EMAIL_DAILY_LIMIT
    assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (_rid(conn, res[-1].json()["public_code"]),)).fetchone()["n"] == 0


@local_db
def test_mail_limit_counts_only_accepted_reports(conn, sent):
    """없는 QR 로 남의 주소를 적어 보내도 그 주소의 하루 한도가 줄지 않는다(접수된 민원만 센다)."""
    addr = f"victim-{uuid.uuid4().hex[:8]}@example.com"
    bad = [_post("NOSUCHQR0000", f"[QA시험] 한도 채우기 {i}", reply_email=addr, reply_email_consent=True) for i in range(mail.EMAIL_DAILY_LIMIT + 2)]
    assert {r.status_code for r in bad} == {404} and sent == []
    r = _post(_qr(conn), "[QA시험] 진짜 민원", reply_email=addr, reply_email_consent=True)
    assert r.status_code == 201 and r.json().get("reply_mail") is True and [m["To"] for m in sent] == [addr]


@local_db
def test_same_ip_hourly_mail_limit(conn, sent, monkeypatch):
    """한 IP 에서 주소를 바꿔 가며 보내도 시간당 한도까지만 메일이 간다. 넘으면 민원은 받고 메일만 안 보낸다."""
    monkeypatch.setattr(mail, "EMAIL_IP_HOURLY_LIMIT", 2)
    res = [_post(_qr(conn), f"[QA시험] IP 메일 한도 {i}", reply_email=f"ip-{uuid.uuid4().hex[:8]}@example.com", reply_email_consent=True) for i in range(3)]
    assert [r.status_code for r in res] == [201, 201, 201]
    assert [r.json().get("reply_mail", False) for r in res] == [True, True, False]
    assert len(sent) == 2
    assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (_rid(conn, res[-1].json()["public_code"]),)).fetchone()["n"] == 0


@local_db
def test_broken_row_fails_alone_and_daily_cap_holds_queue(conn, sent, monkeypatch):
    real = mail.build
    bad: list[str] = []

    def build(row, sender):  # noqa: ANN001
        if row["public_code"] in bad:
            raise ValueError("address parts cannot contain CR or LF")
        return real(row, sender)

    monkeypatch.setattr(mail, "build", build)
    first = _post(_qr(conn), "[QA시험] 회신 메일 정상 1", reply_email=ADDR, reply_email_consent=True).json()["public_code"]
    with TestClient(app) as cl:
        key = {"Idempotency-Key": str(uuid.uuid4())}
        base = {"qr_token": _qr(conn), "text": "[QA시험] 회신 메일 못 만드는 행", "lang": "ko"}
        broken = cl.post("/api/v1/public/reports", json=base, headers=key).json()["public_code"]
        bad.append(broken)
        assert cl.post("/api/v1/public/reports", json={**base, "reply_email": ADDR, "reply_email_consent": True}, headers=key).status_code == 200
    # 메일을 만들 수 없는 행은 그 행만 실패로 닫힌다(다시 맡지 않는다). 접수는 그대로 되고 다른 메일도 간다
    assert _outbox(conn, _rid(conn, broken)) == [("received", "failed")] and _outbox(conn, _rid(conn, first)) == [("received", "done")]
    assert conn.execute("select last_error from app.mail_outbox where report_id = %s", (_rid(conn, broken),)).fetchone()["last_error"] == "ValueError"
    # 하루 발송 상한에 닿으면 보내지 않고 대기에 둔다(접수는 201)
    monkeypatch.setattr(mail, "DAILY_SEND_CAP", 0)
    n = len(sent)
    held = _post(_qr(conn), "[QA시험] 회신 메일 하루 상한", reply_email=ADDR, reply_email_consent=True)
    assert held.status_code == 201 and _outbox(conn, _rid(conn, held.json()["public_code"])) == [("received", None)] and len(sent) == n
    conn.execute("update app.mail_outbox set state = 'skipped' where report_id = %s", (_rid(conn, held.json()["public_code"]),))


async def _staff(c: psycopg.Connection) -> Principal:
    u = c.execute("select user_id, display_name from app.profiles where role = 'duty' order by user_id limit 1").fetchone()
    return Principal(user_id=u["user_id"], role="duty", display_name=u["display_name"], area_ids=["seongsu-cafe", "kondae"])  # 당번은 맡은 상권 신고만 처리한다(12/20)


@local_db
@pytest.mark.asyncio
async def test_reply_and_escalation_mails_through_staff_endpoints(conn, sent):
    """접수 → 진행 안내 → 조치 완료 → 최종 회신, 그리고 다른 민원의 지자체 이관. 직원 끝점 함수를 그대로 부른다(로컬 DB 에는 로그인 스키마가 없다)."""
    codes = [_post(_qr(conn), f"[QA시험] 회신 메일 처리 {i}", reply_email=ADDR, reply_email_consent=True).json()["public_code"] for i in range(2)]
    rid, rid2 = _rid(conn, codes[0]), _rid(conn, codes[1])
    p = await _staff(conn)
    await db.open_pool()
    try:
        res = await staff_reports.approve_reply(rid, staff_reports.ReplyRequest(text="상생지원단이 가게에 안내하러 가고 있어요.", kind="progress"), None, p)
        d = json.loads(res.body)
        assert d["reply_mail"] == {"sent": 1, "pending": 1, "failed": 0}  # 응답은 커밋 전에 만든다: 접수 확인 1통은 보냈고 진행 안내는 보낼 차례
        validate_response("approveReply", 200, d)
        assert "resident@" not in res.body.decode()
        conn.execute("update app.reports set status = 'acked', acked_at = now() where id = %s", (rid,))
        conn.execute("update app.reports set status = 'resolved', resolved_at = now() where id = %s", (rid,))
        res = await staff_reports.approve_reply(rid, staff_reports.ReplyRequest(text="가게에 안내했고 소리를 줄였어요.", kind="final"), None, p)
        assert json.loads(res.body)["reply_mail"] == {"sent": 2, "pending": 1, "failed": 0}
        res = await staff_reports.escalate_report(rid2, staff_reports.ReasonRequest(reason="현장에서 끝내지 못함"), None, p)
        assert json.loads(res.body)["reply_mail"] == {"sent": 1, "pending": 1, "failed": 0}
        async with db.tx() as ac:  # 요청이 끝난 뒤에는 모두 보낸 상태
            assert await mail.detail_state(ac, rid) == {"sent": 3, "pending": 0, "failed": 0}
            assert await mail.detail_state(ac, rid2) == {"sent": 2, "pending": 0, "failed": 0}
        # 가게 계정에는 메일 대상 표시를 내지 않는다
        async with db.tx() as ac:
            store = (await (await ac.execute("select store_ids[1] as s from app.reports where id = %s", (rid,))).fetchone())["s"]
            dm = await staff_reports.load_detail(ac, rid, Principal(user_id=p.user_id, role="merchant", display_name="가게", store_id=store))
        assert "reply_mail" not in dm
    finally:
        await db.close_pool()
    assert _outbox(conn, rid) == [("received", "done"), ("progress", "done"), ("final", "done")]
    assert _outbox(conn, rid2) == [("received", "done"), ("escalated", "done")]
    bodies = [_parts(m)[0] for m in sent]
    assert len(sent) == 5 and all(m["To"] == ADDR for m in sent)
    assert "상생지원단이 가게에 안내하러 가고 있어요." in bodies[2] and "조치 중" in bodies[2]
    assert "가게에 안내했고 소리를 줄였어요." in bodies[3] and "회신 완료" in bodies[3]
    assert "지자체 이관" in bodies[4] and codes[1] in bodies[4]
    keep = conn.execute("select purge_at - now() as d from app.report_contacts where report_id = %s", (rid,)).fetchone()["d"]
    assert 6 <= keep.days <= 7  # 최종 회신 7일 뒤 삭제


@local_db
@pytest.mark.asyncio
async def test_retry_then_fail_and_auto_escalation_and_purge(conn, sent):
    sent.fail = "SMTPServerDisconnected"
    code = _post(_qr(conn), "[QA시험] 회신 메일 재시도", reply_email=ADDR, reply_email_consent=True).json()["public_code"]
    rid = _rid(conn, code)
    o = conn.execute("select state, attempts, last_error, next_try_at > now() as later from app.mail_outbox where report_id = %s", (rid,)).fetchone()
    assert (o["state"], o["attempts"], o["last_error"], o["later"]) == (None, 1, "SMTPServerDisconnected", True)  # 접수는 201, 메일은 나중에 다시
    # 즉시 발송이 통째로 실패하면 5분 동안은 요청 안에서 보내지 않는다(cron 에만 맡김) → 다음 접수는 대기만 남기고 바로 끝난다
    code2 = _post(_qr(conn), "[QA시험] 회신 메일 재시도 2", reply_email=ADDR, reply_email_consent=True).json()["public_code"]
    assert conn.execute("select state, attempts from app.mail_outbox where report_id = %s", (_rid(conn, code2),)).fetchone() == {"state": None, "attempts": 0}
    conn.execute("update app.mail_outbox set state = 'skipped' where report_id = %s", (_rid(conn, code2),))
    await db.open_pool()
    try:
        assert (await mail.dispatch())["claimed"] == 0  # 아직 다시 보낼 때가 아니다
        conn.execute("update app.mail_outbox set attempts = %s, next_try_at = now() where report_id = %s", (mail.MAX_ATTEMPTS - 1, rid))
        assert (await mail.dispatch())["failed"] == 1
        assert _outbox(conn, rid) == [("received", "failed")]
        # 다섯 번 맡고도 못 끝낸 행(보내다 죽은 경우)은 다시 맡지 않고 실패로 닫는다. 스위치가 꺼져 있으면 cron 은 API 를 부르지 않는다
        conn.execute("update app.mail_outbox set state = null, next_try_at = now() where report_id = %s", (rid,))
        assert conn.execute("select app.mail_pending() as p").fetchone()["p"] is True
        _features(conn, False)
        assert conn.execute("select app.mail_pending() as p").fetchone()["p"] is False
        _features(conn, True)
        assert (await mail.dispatch())["claimed"] == 0 and _outbox(conn, rid) == [("received", "failed")]
        async with db.tx() as ac:
            assert await mail.detail_state(ac, rid) == {"sent": 0, "pending": 0, "failed": 1}
        # 자동 이관(sla_tick 과 같은 상태 변경) → 대기 → cron 발송
        sent.fail = None
        conn.execute("update app.reports set status = 'escalated', escalated_at = now() where id = %s", (rid,))
        assert conn.execute("select app.mail_pending() as p").fetchone()["p"] is True
        assert (await mail.dispatch())["sent"] == 1 and "지자체 이관" in _parts(sent[-1])[0]
        # 숨긴 민원: 주소는 바로 삭제 대상, 남은 대기는 보내지 않는다
        conn.execute("insert into app.replies (report_id, lang, approved_text, approved_kind, approved_at) values (%s, 'ko', '보내지 않을 글', 'final', now())", (rid,))
        conn.execute("update app.reports set status = 'hidden', hidden_at = now() where id = %s", (rid,))
        n = len(sent)
        assert (await mail.dispatch())["skipped"] == 1 and len(sent) == n
        assert conn.execute("select app.mail_purge() as n").fetchone()["n"] >= 1
        assert conn.execute("select count(*) as n from app.report_contacts where report_id = %s", (rid,)).fetchone()["n"] == 0
        async with db.tx() as ac:
            assert await mail.detail_state(ac, rid) is None
    finally:
        await db.close_pool()


# ---- 감사 트리아지 (a): 메일 한도·포트 -----------------------------------------
def test_smtp_plain_port_refused(monkeypatch):
    """L32: 465·587 이 아닌 포트는 TLS 없이 로그인·발송하게 되므로 설정 오류(None)로 거부한다."""
    monkeypatch.setenv("MAIL_SMTP_USER", SENDER)
    monkeypatch.setenv("MAIL_SMTP_PASSWORD", "app-password")
    for bad in ("25", "2525", "110", "80", "0", "-1"):
        monkeypatch.setenv("MAIL_SMTP_PORT", bad)
        assert mail.smtp_conf() is None, bad
    for good in (465, 587):
        monkeypatch.setenv("MAIL_SMTP_PORT", str(good))
        conf = mail.smtp_conf()
        assert conf is not None and conf[1] == good


def _pending_reports(conn: psycopg.Connection, monkeypatch, request, n: int) -> list:
    """보내지 않고 대기에만 두는 민원 n건(하루 상한 0 으로 접수)."""
    monkeypatch.setattr(mail, "DAILY_SEND_CAP", 0)
    codes = [_post(_qr(conn), f"[QA시험] 메일 상한 {i}", reply_email=ADDR, reply_email_consent=True).json()["public_code"] for i in range(n)]
    rids = [_rid(conn, c) for c in codes]
    request.addfinalizer(lambda: conn.execute("update app.mail_outbox set state = 'skipped' where report_id = any(%s) and state is null", (rids,)))
    return rids


def _inflight_or_done(conn: psycopg.Connection) -> int:
    return conn.execute(
        "select count(*) as n from app.mail_outbox where (state = 'done' and sent_at > now() - interval '1 day') "
        "or (state = 'sending' and claimed_at > now() - interval '1 day')"
    ).fetchone()["n"]


@local_db
@pytest.mark.asyncio
async def test_mail_cap_counts_inflight(conn, sent, monkeypatch, request):
    """M5(a): 하루 상한은 보낸 것(done)뿐 아니라 보내는 중(sending)도 센다."""
    rids = _pending_reports(conn, monkeypatch, request, 3)
    conn.execute("update app.mail_outbox set state = 'sending', claimed_at = now(), attempts = 1 where report_id = %s", (rids[0],))
    monkeypatch.setattr(mail, "DAILY_SEND_CAP", _inflight_or_done(conn) + 1)  # 방이 한 통만 남았다
    await db.open_pool()
    try:
        res = await mail.dispatch(rids)
    finally:
        await db.close_pool()
    assert res["claimed"] == 1 and len(sent) == 1, res


@local_db
@pytest.mark.asyncio
async def test_mail_cap_holds_under_concurrent_dispatch(conn, sent, monkeypatch, request):
    """M5(a): 두 발송이 동시에 와도 상한을 넘겨 선점하지 않는다(계산과 선점이 한 트랜잭션·잠금 안)."""
    import asyncio

    rids = _pending_reports(conn, monkeypatch, request, 6)
    monkeypatch.setattr(mail, "DAILY_SEND_CAP", _inflight_or_done(conn) + 2)
    await db.open_pool()
    try:
        a, b = await asyncio.gather(mail.dispatch(rids, limit=6), mail.dispatch(rids, limit=6))
    finally:
        await db.close_pool()
    assert a["claimed"] + b["claimed"] == 2 and len(sent) == 2, (a, b)


@local_db
@pytest.mark.asyncio
async def test_staff_reply_before_received_mail(conn, sent, monkeypatch, request):
    """M5(a): 방이 모자라면 '접수됨'(received)보다 직원 회신·진행 안내·이관 메일을 먼저 보낸다."""
    rids = _pending_reports(conn, monkeypatch, request, 2)
    # 접수 확인(received)은 이미 id 가 작다. 더 늦게 생긴 직원 회신 메일(progress)을 같은 묶음에 넣는다.
    conn.execute("insert into app.mail_outbox (report_id, kind) values (%s, 'progress')", (rids[1],))
    monkeypatch.setattr(mail, "DAILY_SEND_CAP", _inflight_or_done(conn) + 1)
    await db.open_pool()
    try:
        res = await mail.dispatch(rids, limit=10)
    finally:
        await db.close_pool()
    assert res["claimed"] == 1
    states = {(r["kind"], r["report_id"] == rids[1]): r["state"] for r in conn.execute(
        "select kind, report_id, state from app.mail_outbox where report_id = any(%s)", (rids,)).fetchall()}
    assert states[("progress", True)] is not None and states[("received", False)] is None and states[("received", True)] is None

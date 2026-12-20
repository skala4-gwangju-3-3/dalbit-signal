"""로컬 시험용 가짜 Supabase Auth(GoTrue). 운영 Supabase 와 무관하다. 표준 라이브러리 + pyjwt + psycopg.
제공: GET /auth/v1/.well-known/jwks.json, POST /auth/v1/token?grant_type=password|refresh_token,
      GET/POST /auth/v1/admin/users, PUT /auth/v1/admin/users/<id> (seed_accounts.py 가 쓰는 것만)
사용: python fakegotrue.py <포트> <DB포트>   (DB: 127.0.0.1:<DB포트> postgres/pw, auth.users 에 행을 넣는다)
"""
import json
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import jwt
import psycopg
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

PORT, DBPORT = int(sys.argv[1]), int(sys.argv[2])
KEY = ec.generate_private_key(ec.SECP256R1())
JWK = json.loads(ECAlgorithm(ECAlgorithm.SHA256).to_jwk(KEY.public_key()))
JWK.update({"kid": "local-1", "alg": "ES256", "use": "sig"})
USERS: dict[str, dict] = {}  # email -> {id, email, password}
DSN = f"postgresql://postgres:pw@127.0.0.1:{DBPORT}/postgres"


def token(u: dict) -> dict:
    now = int(time.time())
    at = jwt.encode({"sub": u["id"], "aud": "authenticated", "role": "authenticated", "email": u["email"], "iat": now, "exp": now + 3600},
                    KEY, algorithm="ES256", headers={"kid": "local-1"})
    return {"access_token": at, "refresh_token": "rt:" + u["id"], "token_type": "bearer", "expires_in": 3600, "user": {"id": u["id"], "email": u["email"]}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # noqa: ANN002
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):  # noqa: N802
        p = urlparse(self.path).path
        if p.endswith("/.well-known/jwks.json"):
            return self._send(200, {"keys": [JWK]})
        if p.endswith("/admin/users"):
            return self._send(200, {"users": [{"id": u["id"], "email": u["email"]} for u in USERS.values()]})
        self._send(404, {"error": "nf"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        b = self._body()
        if u.path.endswith("/token"):
            gt = parse_qs(u.query).get("grant_type", [""])[0]
            if gt == "password":
                usr = USERS.get(b.get("email", ""))
                if not usr or usr["password"] != b.get("password"):
                    return self._send(400, {"error": "invalid_grant", "error_description": "Invalid login credentials"})
                return self._send(200, token(usr))
            if gt == "refresh_token":
                uid = str(b.get("refresh_token", "")).removeprefix("rt:")
                usr = next((x for x in USERS.values() if x["id"] == uid), None)
                return self._send(200, token(usr)) if usr else self._send(400, {"error": "invalid_grant"})
        if u.path.endswith("/admin/users"):
            uid = str(uuid.uuid4())
            with psycopg.connect(DSN, autocommit=True) as c:
                c.execute("insert into auth.users (id, aud, role, email, confirmed_at, created_at, updated_at) values (%s,'authenticated','authenticated',%s, now(), now(), now())",
                          (uid, b["email"]))
            USERS[b["email"]] = {"id": uid, "email": b["email"], "password": b["password"]}
            return self._send(200, {"id": uid, "email": b["email"]})
        self._send(404, {"error": "nf"})

    def do_PUT(self):  # noqa: N802
        uid = urlparse(self.path).path.rsplit("/", 1)[-1]
        usr = next((x for x in USERS.values() if x["id"] == uid), None)
        if not usr:
            return self._send(404, {"error": "nf"})
        usr["password"] = self._body().get("password", usr["password"])
        self._send(200, {"id": uid})


if __name__ == "__main__":
    with psycopg.connect(DSN) as c:  # 이미 있는 auth.users 를 불러온다(비밀번호 모름 → seed 가 PUT 으로 다시 정한다)
        for uid, email in c.execute("select id::text, email from auth.users where email is not null"):
            USERS[email] = {"id": uid, "email": email, "password": None}
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()

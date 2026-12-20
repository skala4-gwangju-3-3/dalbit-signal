// QR 러시(시나리오 A) + 직원 화면(시나리오 B) 동시 5분. 대상: 로컬 uvicorn 4워커 → 운영 Supabase(서울).
// Vercel에는 걸지 않는다. AI_MODE=mock.
// 실행: loadtest/run_k6.sh <라벨>  (비밀값은 비밀 파일에서 환경 변수로만 읽는다)
import http from "k6/http";
import { check, sleep } from "k6";
import exec from "k6/execution";
import { sanitizeSummary } from "./summary_scrub.mjs";

const BASE = __ENV.BASE || "http://127.0.0.1:8000";
const QRS = (__ENV.QRS || "").split(",").filter(Boolean);
const DUR_S = Number(__ENV.DUR_S || 300);
const VUS = Number(__ENV.VUS || 150);
const CSRF = { "X-Requested-With": "dalbit-web" };
const TEXTS = [
  "[부하] 골목에 쓰레기가 쌓였어요",
  "[부하] 가게 앞에서 너무 시끄러워요",
  "[부하] 인도에 오토바이가 세워져 있어요",
  "[부하] 담배 연기가 들어와요",
  "[부하] 술 취한 사람이 길에 누워 있어요",
  "[부하] 음악 소리가 너무 커요",
  "[부하] 음식물 쓰레기 냄새가 나요",
  "[부하] 차가 골목을 막고 있어요",
  "[부하] 새벽에 고성방가가 있어요",
  "[부하] 전단지가 길에 흩어져 있어요",
];

export const options = {
  scenarios: {
    A: {
      executor: "ramping-vus",
      exec: "resident",
      startVUs: 0,
      stages: [
        { duration: "60s", target: VUS },
        { duration: `${DUR_S - 60}s`, target: VUS },
      ],
      gracefulRampDown: "5s",
      gracefulStop: "10s",
    },
    B: { executor: "constant-vus", exec: "staff", vus: 10, duration: `${DUR_S}s`, gracefulStop: "10s" },
  },
  thresholds: {
    "http_req_failed{scenario:A}": ["rate<0.005"],
    "http_req_failed{scenario:B}": ["rate<0.001"],
    "http_req_duration{kind:read}": ["p(95)<300"],
    "http_req_duration{kind:write}": ["p(95)<600"],
    "http_req_duration{kind:staff_list}": ["p(95)<400"],
  },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max", "count"],
};

function uuid() {
  const h = "0123456789abcdef";
  let s = "";
  for (let i = 0; i < 32; i++) s += h[Math.floor(Math.random() * 16)];
  return `${s.slice(0, 8)}-${s.slice(8, 12)}-4${s.slice(13, 16)}-a${s.slice(17, 20)}-${s.slice(20, 32)}`;
}

export function setup() {
  const sessions = {};
  const ip = `10.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}.1`; // 로그인 IP 한도(IP당 10분 50회, 이메일당 5회) 재실행 충돌 방지용(로컬 전용). 서버가 읽는 헤더는 X-Real-IP 뿐이다
  for (const role of ["merchant1", "merchant2", "merchant3", "duty", "ops"]) {
    const r = http.post(
      `${BASE}/api/v1/auth/login`,
      JSON.stringify({ email: __ENV[`DEMO_EMAIL_${role}`], password: __ENV[`DEMO_PASSWORD_${role}`] }),
      { headers: { "Content-Type": "application/json", "X-Real-IP": ip, ...CSRF }, tags: { kind: "login" } },
    );
    if (r.status !== 200) throw new Error(`login ${role} ${r.status}`);
    sessions[role] = r.cookies.dalbit_session[0].value;
  }
  return { sessions, started: Date.now() - 2000 };
}

export function resident() {
  const t0 = Date.now();
  const qr = QRS[exec.vu.idInTest % QRS.length];
  // 시민 한 명 = IP 하나. 150명이 모두 127.0.0.1 이면 같은 IP 10분 20대 한도(새 기기 쿠키 발급·쿠키 없는 접수)에 걸린다.
  // 로컬 uvicorn 을 TRUST_PROXY_HEADERS=1 로 띄운 run_k6.sh 에서만 읽힌다(운영은 Vercel 이 이 헤더를 덮어쓴다 → 운영 한도는 그대로).
  const ip = `10.${exec.vu.idInTest % 250}.${exec.vu.iterationInInstance % 250}.1`;
  const RIP = { "X-Real-IP": ip };
  const z = http.get(`${BASE}/api/v1/public/zones/${qr}`, { headers: RIP, tags: { kind: "read", name: "zone" } });
  check(z, { "zone 200": (r) => r.status === 200 });
  sleep(1 + Math.random() * 2);
  const key = uuid();
  const body = JSON.stringify({ qr_token: qr, text: TEXTS[exec.vu.idInTest % TEXTS.length] + ` #${exec.vu.idInTest}`, lang: "ko" });
  const params = { headers: { "Content-Type": "application/json", "Idempotency-Key": key, ...RIP, ...CSRF }, tags: { kind: "write", name: "create" } };
  const c = http.post(`${BASE}/api/v1/public/reports`, body, params);
  check(c, { "create 201": (r) => r.status === 201 });
  if (c.status !== 201) return sleep(Math.max(0, DUR_S - (Date.now() - t0) / 1000 - 15));
  // 시나리오 C 일부: 10%는 같은 키로 한 번 더(중복 생성 0 확인)
  if (exec.vu.idInTest % 10 === 0) {
    const d = http.post(`${BASE}/api/v1/public/reports`, body, { ...params, tags: { kind: "write", name: "create_dup" } });
    check(d, { "dup same code": (r) => r.status === 200 && r.json("public_code") === c.json("public_code") });
  }
  const { public_code: code, status_token: tok } = c.json();
  http.post(`${BASE}/api/v1/public/reports/${code}/classify?t=${tok}`, null, { headers: { ...RIP, ...CSRF }, tags: { kind: "write", name: "classify" } });
  let etag = null;
  const until = t0 + (DUR_S - exec.vu.idInTest * (60 / VUS)) * 1000 - 12000;
  while (Date.now() < until) {
    sleep(3);
    const h = etag ? { ...RIP, "If-None-Match": etag } : { ...RIP };
    const s = http.get(`${BASE}/api/v1/public/reports/${code}?t=${tok}`, { headers: h, tags: { kind: "read", name: "status" }, responseCallback: http.expectedStatuses(200, 304) });
    check(s, { "status 200/304": (r) => r.status === 200 || r.status === 304 });
    if (s.headers.Etag) etag = s.headers.Etag;
  }
  sleep(60);
}

export function staff(data) {
  const v = exec.vu.idInTest; // B의 VU 10개: 6 가게, 2 당번, 2 운영
  const idx = (v - 1) % 10;
  const role = idx < 6 ? `merchant${(idx % 3) + 1}` : idx < 8 ? "duty" : "ops";
  const h = { headers: { Cookie: `dalbit_session=${data.sessions[role]}`, ...CSRF } };
  const hj = { headers: { ...h.headers, "Content-Type": "application/json" } };
  const period = role === "ops" ? 5 : 3;
  let since = null;
  let lastAct = Date.now();
  const end = Date.now() + (DUR_S - 2) * 1000;
  while (Date.now() < end) {
    const q = since ? `&since=${encodeURIComponent(since)}` : "";
    const l = http.get(`${BASE}/api/v1/reports?limit=100${q}`, { ...h, tags: { kind: "staff_list", name: "list" } });
    check(l, { "list 200": (r) => r.status === 200 });
    http.get(`${BASE}/api/v1/notifications`, { ...h, tags: { kind: "staff_read", name: "notifications" } });
    if (role === "ops") http.get(`${BASE}/api/v1/metrics/summary`, { ...h, tags: { kind: "staff_read", name: "metrics" } });
    if (l.status === 200 && l.json("server_time")) since = l.json("server_time");
    if (role === "duty" && Date.now() - lastAct > 20000) {
      lastAct = Date.now();
      const items = l.status === 200 ? l.json("items") || [] : [];
      // 이번 부하 시험이 만든 신고만 처리한다(합성·시연 신고는 건드리지 않는다). 당번 둘은 서로 다른 건을 고른다(실제 근무처럼).
      const cands = items.filter((x) => ["received", "assigned"].includes(x.status) && Date.parse(x.created_at) >= data.started);
      const target = cands[idx - 6];
      if (target) {
        const ok409 = { responseCallback: http.expectedStatuses({ min: 200, max: 299 }, 409) };
        const a = http.post(`${BASE}/api/v1/reports/${target.id}/ack`, null, { ...h, ...ok409, tags: { kind: "staff_write", name: "ack" } });
        const r = http.post(`${BASE}/api/v1/reports/${target.id}/resolve`, JSON.stringify({ code: "cleaned" }), { ...hj, ...ok409, tags: { kind: "staff_write", name: "resolve" } });
        const d = http.post(`${BASE}/api/v1/reports/${target.id}/reply-draft`, "{}", { ...hj, ...ok409, tags: { kind: "staff_write", name: "draft" } });
        const p = http.post(`${BASE}/api/v1/reports/${target.id}/reply`, JSON.stringify({ text: "[부하] 확인하고 조치했습니다. 감사합니다.", kind: "final" }), { ...hj, ...ok409, tags: { kind: "staff_write", name: "reply" } });
        check(null, { "duty flow ok": () => [a, r, d, p].every((x) => x.status < 300 || x.status === 409) });
      }
    }
    sleep(period);
  }
}

// 요약은 setup() 반환값(직원 세션)을 뺀 것만 SUMMARY_OUT 에 쓴다. --summary-export 는 쓰지 않는다(원본이 그대로 나간다).
export function handleSummary(data) {
  const clean = sanitizeSummary(data);
  const out = {};
  if (__ENV.SUMMARY_OUT) out[__ENV.SUMMARY_OUT] = JSON.stringify(clean, null, 1);
  const d = (clean.metrics && clean.metrics.http_req_duration && clean.metrics.http_req_duration.values) || {};
  out.stdout = `http_req_duration p95=${d["p(95)"]} avg=${d.avg}\n`;
  return out;
}

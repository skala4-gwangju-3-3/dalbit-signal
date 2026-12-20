// k6 요약에서 세션 값을 뺀다. k6 의 setup() 반환값(직원 세션 쿠키)이 요약 파일로 새지 않게 한다.
// 순수 자바스크립트(k6 모듈을 쓰지 않는다)라 node 로도 시험한다: scripts/tests/test_k6_summary.py
const DROP_KEYS = new Set(["setup_data", "setupData", "sessions", "session", "cookies", "cookie"]);
// Fernet 토큰(gAAAA…)과 dalbit_session=… 모양은 값이 어디 들어 있어도 지운다
const FERNET = /gAAAA[A-Za-z0-9_-]{20,}={0,2}/g;
const COOKIE = /dalbit_session=[^;\s"']*/g;

function scrubString(s) {
  return s.replace(COOKIE, "dalbit_session=<제거>").replace(FERNET, "<제거>");
}

export function sanitizeSummary(x) {
  if (typeof x === "string") return scrubString(x);
  if (Array.isArray(x)) return x.map(sanitizeSummary);
  if (x && typeof x === "object") {
    const out = {};
    for (const [k, v] of Object.entries(x)) {
      if (DROP_KEYS.has(k)) continue;
      out[scrubString(k)] = sanitizeSummary(v);
    }
    return out;
  }
  return x;
}


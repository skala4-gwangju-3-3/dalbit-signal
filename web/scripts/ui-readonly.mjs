import { request } from "playwright";
import { readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { setTimeout as sleep } from "node:timers/promises";

// Only login creates a session. Forward no browser headers, cookies or bodies.
// One rate-limited GET per role and resource, reused in memory across widths.
export async function readOnly(file) {
  const baseURL = "https://dalbit-signal.vercel.app";
  const accounts = parseEnv(readFileSync(file, "utf8"));
  const clients = new Map(),
    cache = new Map();
  let last = 0;
  async function pace() {
    const time = Math.max(last + 1050, Date.now());
    last = time;
    await sleep(time - Date.now());
  }
  for (const role of ["public", "ops", "gu", "merchant1", "duty"]) {
    const client = await request.newContext({
      baseURL,
      extraHTTPHeaders: { "X-Requested-With": "dalbit-web" },
    });
    clients.set(role, client);
    if (role === "public") continue;
    const email = accounts["DEMO_EMAIL_" + role],
      password = accounts["DEMO_PASSWORD_" + role];
    if (!email || !password) throw Error("시연 계정 누락: " + role);
    await pace();
    const response = await client.post("/api/v1/auth/login", {
      data: { email, password },
      maxRedirects: 0,
    });
    if (!response.ok()) throw Error(`로그인 ${role}: ${response.status()}`);
  }
  function get(role, path) {
    if (!path.startsWith("/api/")) throw Error("조회 주소 오류");
    const key = role + ":" + path;
    if (!cache.has(key))
      cache.set(
        key,
        (async () => {
          await pace();
          const res = await clients.get(role).get(path, { maxRedirects: 0 });
          if (!res.ok()) throw Error("조회 실패 " + res.status());
          return res.json();
        })(),
      );
    return cache.get(key);
  }
  const areas = await get("ops", "/api/v1/areas");
  const qr = areas.areas
    .flatMap((a) => a.zones)
    .find((z) => z.id === "SS-2")?.qr_token;
  if (!qr) throw Error("시연 구역 없음");
  const errors = [];
  return {
    qr,
    errors,
    route: (role) => async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      if (req.method() !== "GET") {
        errors.push("쓰기 차단");
        return route.abort();
      }
      // Keep a single consistent snapshot, including unchanged rows on polling.
      url.searchParams.delete("since");
      try {
        const json = await get(role, url.pathname + url.search);
        await route.fulfill({ json });
      } catch (error) {
        const reason = /^조회 실패 \d+$/.test(error.message) ? error.message : error.name;
        errors.push(`${role}: ${reason}`);
        await route.abort().catch(() => {});
      }
    },
    close: () => Promise.all([...clients.values()].map((c) => c.dispose())),
  };
}

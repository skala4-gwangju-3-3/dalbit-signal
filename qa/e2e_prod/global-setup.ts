import { request, type FullConfig } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync, chmodSync } from "node:fs";
import { dirname, join } from "node:path";
// 비밀값은 파일에서 읽고 화면·로그에 찍지 않는다.
const ROOT = join(__dirname, "..", "..");
export const STATE = process.env.DALBIT_E2E_STATE ?? join(ROOT, ".qa-state", "e2e_prod", "state");
// 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env. demo_accounts.env 는 같은 폴더에서 읽는다.
const SECRETS_ENV = process.env.DALBIT_SECRETS || join(ROOT, ".env");
const SECRETS = dirname(existsSync(SECRETS_ENV) ? realpathSync(SECRETS_ENV) : SECRETS_ENV);
function env(file: string) {
  const out: Record<string, string> = {};
  for (const line of readFileSync(join(SECRETS, file), "utf8").split("\n")) {
    const m = line.match(/^\s*([A-Za-z0-9_]+)\s*=\s*(.*)\s*$/);
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
  return out;
}
export default async function setup(config: FullConfig) {
  const base = config.projects[0].use.baseURL!;
  mkdirSync(STATE, { recursive: true, mode: 0o700 });
  // 시연 구역(SS-2) QR 토큰: 인쇄물에 들어가는 값이지만 그래도 찍지 않는다.
  const qr = execFileSync(
    "bash",
    [join(ROOT, "tools/psql_supabase.sh"), "session", "-At", "-c", "select qr_token from app.zones where id='SS-2'"],
    { encoding: "utf8" },
  ).trim();
  if (!qr) throw Error("QR 토큰을 못 읽음");
  writeFileSync(join(STATE, "qr.txt"), qr, { mode: 0o600 });
  const demo = env("demo_accounts.env");
  for (const role of ["merchant1", "duty", "ops", "gu"]) {
    const file = join(STATE, role + ".json");
    const ctx = await request.newContext({ baseURL: base });
    const r = await ctx.post("/api/v1/auth/login", {
      headers: { "X-Requested-With": "dalbit-web" },
      data: { email: demo["DEMO_EMAIL_" + role], password: demo["DEMO_PASSWORD_" + role] },
    });
    if (r.status() !== 200) throw Error(`로그인 실패 ${role}: HTTP ${r.status()}`);
    await ctx.storageState({ path: file });
    chmodSync(file, 0o600);
    await ctx.dispose();
  }
}

import { request, type FullConfig } from "@playwright/test";
import { chmodSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { STATE, ROLES, env, psql } from "./paths";
// 비밀값은 파일에서 읽고 화면·로그에 찍지 않는다(qa/e2e_prod/global-setup.ts 방식).
export default async function setup(config: FullConfig) {
  const base = config.projects[0].use.baseURL!;
  mkdirSync(STATE, { recursive: true, mode: 0o700 });
  // 실행마다 번호. 이 실행에서 만든 신고 번호를 created-<RUN>.txt 에 모았다가 teardown 이 is_test·보관 처리한다.
  const run = process.env.QA_RUN_ID ?? `${Date.now()}`;
  process.env.QA_RUN_ID = run;
  writeFileSync(join(STATE, `created-${run}.txt`), "", { mode: 0o600 });
  // 시연 구역(SS-2) QR 토큰: 인쇄물에 들어가는 값이지만 그래도 찍지 않는다.
  const qr = psql("select qr_token from app.zones where id='SS-2'");
  if (!qr) throw Error("QR 토큰을 못 읽음");
  writeFileSync(join(STATE, "qr.txt"), qr, { mode: 0o600 });
  const demo = env("demo_accounts.env");
  for (const role of ROLES) {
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

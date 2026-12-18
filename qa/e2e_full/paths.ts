import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { dirname, join } from "node:path";
// 경로·비밀 읽기·psql. 값은 찍지 않는다.
export const ROOT = join(__dirname, "..", "..");
// 로그인 상태·스크린샷은 git이 무시하는 .qa-state/ 아래가 기본이다(QA_STATE·QA_SHOTS 로 바꿀 수 있다).
export const STATE = process.env.QA_STATE ?? join(ROOT, ".qa-state", "e2e_full", "state");
export const SHOTS = process.env.QA_SHOTS ?? join(ROOT, ".qa-state", "e2e_full", "screens");
// 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env. demo_accounts.env 등은 같은 폴더에서 읽는다.
const SECRETS_ENV = process.env.DALBIT_SECRETS || join(ROOT, ".env");
const SECRETS = dirname(existsSync(SECRETS_ENV) ? realpathSync(SECRETS_ENV) : SECRETS_ENV);
export const ROLES = ["merchant1", "merchant2", "duty", "ops", "gu"] as const;
export type Role = (typeof ROLES)[number];
export function env(file: string) {
  const out: Record<string, string> = {};
  for (const line of readFileSync(join(SECRETS, file), "utf8").split("\n")) {
    const m = line.match(/^\s*([A-Za-z0-9_]+)\s*=\s*(.*)\s*$/);
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, "");
  }
  return out;
}
/** 한 줄 SQL을 실행하고 결과(-At)를 돌려준다. 시험 정리·DB 대조에만 쓴다. */
export function psql(sql: string): string {
  return execFileSync("bash", [join(ROOT, "tools/psql_supabase.sh"), "session", "-At", "-c", sql], { encoding: "utf8" }).trim();
}

import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
// 경로·비밀 읽기·psql. 값은 찍지 않는다.
export const STATE =
  process.env.QA_STATE ?? "<scratch>/qa/state";
export const SHOTS =
  process.env.QA_SHOTS ?? "<local>/qa-screens";
const SECRETS = "<local>/secrets";
export const ROOT = join(__dirname, "..", "..");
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

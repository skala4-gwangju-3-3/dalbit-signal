import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { STATE, psql } from "./paths";
// 이 실행에서 만든 신고(번호 목록)를 is_test 표시 + 보관 처리한다(삭제하지 않음). 알림도 무효로.
export default async function teardown() {
  const run = process.env.QA_RUN_ID;
  if (!run) return;
  const file = join(STATE, `created-${run}.txt`);
  if (!existsSync(file)) return;
  const codes = [...new Set(readFileSync(file, "utf8").split("\n").map((s) => s.trim()).filter((s) => /^[A-Z0-9]{2,4}-[A-Z0-9]{3,5}$/.test(s)))];
  if (!codes.length) return;
  const list = codes.map((c) => `'${c}'`).join(",");
  psql(
    `update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code in (${list}) and not is_demo_case)`,
  );
  const n = psql(
    `with u as (update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code in (${list}) and not is_demo_case and not is_synthetic returning 1) select count(*) from u`,
  );
  console.log(`[teardown] 시험 신고 ${n}건 is_test·보관 처리`);
}

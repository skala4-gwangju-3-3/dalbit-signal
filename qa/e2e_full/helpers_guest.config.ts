import { defineConfig } from "@playwright/test";
import full from "./playwright.config";

// NODE_PATH="$PWD/web/node_modules" web/node_modules/.bin/playwright test -c qa/e2e_full/helpers_guest.config.ts
// 기본 설정의 직원 로그인·DB 준비/정리를 실행하지 않는다. 원격은 한 세션만 확인한다.
const baseURL = process.env.BASE_URL ?? "http://localhost:3104";
const local = ["localhost", "127.0.0.1", "[::1]"].includes(new URL(baseURL).hostname);
export default defineConfig({
  ...full,
  globalSetup: undefined,
  globalTeardown: undefined,
  testMatch: /\/(95_guest|96_guest_roles)\.spec\.ts$/,
  grep: local ? undefined : /@guest-smoke/,
  projects: full.projects?.filter((p) => local || p.name === "d1440"),
  use: { ...full.use, baseURL, serviceWorkers: "block", trace: "off" },
});

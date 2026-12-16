import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
// Static HTML route handlers are not listed in Next's client chunk report.
const home = readFileSync(".next/server/app/index.body", "utf8");
if (/<script\b/i.test(home)) throw Error("메인 정적 화면에 스크립트가 있습니다");
console.log("/ 0 gzip bytes OK (static HTML)");
for (const { route, firstLoadChunkPaths } of JSON.parse(
  readFileSync(".next/diagnostics/route-bundle-stats.json", "utf8"),
)) {
  const size = firstLoadChunkPaths.reduce(
    (sum, file) => sum + gzipSync(readFileSync(file), { level: 9 }).length,
    0,
  );
  const limit = /^\/(r|s)\//.test(route) ? 150 : 350;
  console.log(route, size, "gzip bytes", size <= limit * 1024 ? "OK" : "OVER");
  if (size > limit * 1024) process.exitCode = 1;
}

import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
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

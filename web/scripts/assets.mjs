import { cpSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
const dir = "node_modules/pretendard/dist/web/variable/";
mkdirSync("public/fonts", { recursive: true });
for (const name of [
  "woff2-dynamic-subset",
  "pretendardvariable-dynamic-subset.css",
])
  cpSync(dir + name, "public/fonts/" + name, { recursive: true });
if (existsSync("node_modules/pretendard/LICENSE"))
  cpSync("node_modules/pretendard/LICENSE", "public/fonts/LICENSE");
if (existsSync("../contracts/mock/manifest.json")) await import("./mock.mjs");
else
  writeFileSync(
    "src/mocks/fixtures.json",
    '{"routes":[],"responses":[],"files":{}}',
  );

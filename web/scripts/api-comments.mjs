import { readFileSync, writeFileSync } from "node:fs";
// Internal signing details in contract comments are not part of the browser types.
const path = "src/lib/api/schema.d.ts";
writeFileSync(
  path,
  readFileSync(path, "utf8").replace(
    /^ *\/\*\* @description HMAC-SHA256\(.*\*\/\r?\n/gm,
    "",
  ),
);

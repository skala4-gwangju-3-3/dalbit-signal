import { existsSync, unlinkSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
if (process.env.NEXT_PUBLIC_API_MOCKING === "on")
  execFileSync("npm", ["run", "prepare:mock"], { stdio: "inherit" });
else {
  if (existsSync("public/mockServiceWorker.js"))
    unlinkSync("public/mockServiceWorker.js");
  // Never package generated contract samples with the real service.
  writeFileSync(
    "src/mocks/fixtures.json",
    JSON.stringify({ routes: [], responses: [], files: {} }),
  );
}

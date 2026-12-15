import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { parse } from "yaml";
const read = (f) => readFileSync("../contracts/" + f, "utf8");
const { responses } = JSON.parse(read("mock/manifest.json"));
const routes = [];
for (const [url, methods] of Object.entries(parse(read("openapi.yaml")).paths))
  for (const [method, op] of Object.entries(methods)) {
    if (responses.some((r) => r.operationId === op.operationId))
      routes.push({
        path: url.replace(/\{(\w+)\}/g, ":$1"),
        method,
        id: op.operationId,
        roles: op["x-roles"],
      });
  }
const files = Object.fromEntries(
  [...new Set(responses.map((r) => r.file).filter(Boolean))].map((file) => [
    file,
    JSON.parse(read("mock/" + file)),
  ]),
);
mkdirSync("src/mocks", { recursive: true });
writeFileSync(
  "src/mocks/fixtures.json",
  JSON.stringify({ routes, responses, files }),
);

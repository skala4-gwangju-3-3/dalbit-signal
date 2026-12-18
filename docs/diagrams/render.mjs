// 사용: 저장소 맨 위에서 `node docs/diagrams/render.mjs`
// overview.html 을 Playwright(Chromium)로 열어 2배 해상도 PNG(docs/images/overview.png)로 저장한다.
// Playwright는 web/ 에 이미 있다(`cd web && npm ci`, 처음이면 `npx playwright install chromium`).
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..', '..');
let chromium;
for (const base of [root, path.join(root, 'web'), here]) {
  try { ({ chromium } = createRequire(path.join(base, 'x.js'))('playwright')); break; } catch {}
}
if (!chromium) { console.error('playwright 를 찾지 못했다. cd web && npm ci 를 먼저 실행한다.'); process.exit(1); }

const out = path.join(root, 'docs', 'images', 'overview.png');
fs.mkdirSync(path.dirname(out), { recursive: true });
const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}); // 기본 Chromium이 없으면 CHROME_PATH 로 Chrome 경로를 준다
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
await page.goto(pathToFileURL(path.join(here, 'overview.html')).href);
await page.waitForSelector('body[data-ready="1"]');
await page.waitForTimeout(400); // 글꼴 조각 내려받기 대기
await page.locator('#card').screenshot({ path: out });
await browser.close();
console.log('저장:', path.relative(root, out));

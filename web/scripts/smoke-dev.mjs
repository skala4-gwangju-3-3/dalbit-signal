// 목 모드 dev 서버를 띄워 주요 화면이 200으로 열리는지 본다(맥·윈도우·리눅스 공통, 비밀값 불필요).
import { spawn, execSync } from "node:child_process";

const paths = ["/", "/guest", "/try", "/signal", "/about/data"];
const port = process.env.PORT || "3000";
const win = process.platform === "win32";
const child = spawn("npm run dev", { shell: true, stdio: "inherit", detached: !win, env: { ...process.env, PORT: port } });
const stop = () => {
  try {
    if (win) execSync(`taskkill /pid ${child.pid} /T /F`, { stdio: "ignore" });
    else process.kill(-child.pid, "SIGTERM");
  } catch {}
};

let failed = false;
try {
  const deadline = Date.now() + 120_000;
  for (;;) {
    try {
      if ((await fetch(`http://localhost:${port}/`)).ok) break;
    } catch {}
    if (Date.now() > deadline) throw new Error("dev 서버가 120초 안에 뜨지 않았습니다");
    await new Promise((r) => setTimeout(r, 1000));
  }
  for (const p of paths) {
    const res = await fetch(`http://localhost:${port}${p}`);
    const body = await res.text();
    const ok = res.status === 200 && body.includes("달빛신호등");
    console.log(`${ok ? "OK  " : "FAIL"} ${res.status} ${p}`);
    if (!ok) failed = true;
  }
} catch (e) {
  console.error(String(e));
  failed = true;
} finally {
  stop();
}
process.exit(failed ? 1 : 0);

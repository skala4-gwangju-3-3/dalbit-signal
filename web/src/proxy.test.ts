import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { config, proxy } from "./proxy";

// 화면 보안 헤더(CSP·HSTS·프레임·MIME·리퍼러·권한)는 src/proxy.ts 한 곳에서 만든다. 지도 출처 등을 고치다 느슨해지지 않게 고정한다.
const call = () => proxy(new NextRequest("https://dalbit-signal.vercel.app/r/abc"));
const csp = (res: Response) => res.headers.get("content-security-policy") ?? "";
const directive = (policy: string, name: string) =>
  policy.split(";").map((s) => s.trim()).find((s) => s === name || s.startsWith(`${name} `)) ?? "";

afterEach(() => vi.unstubAllEnvs());

describe("proxy 보안 헤더", () => {
  it("고정 헤더 5종", () => {
    vi.stubEnv("NODE_ENV", "production");
    const h = call().headers;
    expect(h.get("strict-transport-security")).toBe("max-age=31536000");
    expect(h.get("x-content-type-options")).toBe("nosniff");
    expect(h.get("x-frame-options")).toBe("DENY");
    expect(h.get("referrer-policy")).toBe("strict-origin-when-cross-origin");
    expect(h.get("permissions-policy")).toBe("camera=(), microphone=(), geolocation=()");
  });

  it("운영 CSP: 기본 self, 프레임·object 금지, unsafe-eval 없음, nonce 있음", () => {
    vi.stubEnv("NODE_ENV", "production");
    const p = csp(call());
    expect(directive(p, "default-src")).toBe("default-src 'self'");
    expect(directive(p, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(p, "object-src")).toBe("object-src 'none'");
    expect(directive(p, "base-uri")).toBe("base-uri 'self'");
    expect(directive(p, "form-action")).toBe("form-action 'self'");
    expect(p).toContain("upgrade-insecure-requests");
    expect(p).not.toContain("unsafe-eval");
    expect(p).not.toContain("ws://");
    expect(directive(p, "script-src")).toMatch(/^script-src 'self' 'nonce-[A-Za-z0-9+/=]+'/);
    expect(directive(p, "script-src")).not.toContain("'unsafe-inline'"); // 스크립트는 nonce 로만
  });

  it("지도 출처는 정해진 곳만(모든 출처 * 금지)", () => {
    vi.stubEnv("NODE_ENV", "production");
    const p = csp(call());
    expect(directive(p, "script-src")).toContain("https://dapi.kakao.com");
    for (const name of ["script-src", "connect-src", "img-src", "default-src"]) expect(directive(p, name).split(/\s+/)).not.toContain("*");
    expect(directive(p, "connect-src")).not.toContain("http:");
  });

  it("개발 모드에서만 unsafe-eval·ws 를 허용한다", () => {
    vi.stubEnv("NODE_ENV", "development");
    expect(csp(call())).toContain("'unsafe-eval'");
    vi.stubEnv("NODE_ENV", "production");
    expect(csp(call())).not.toContain("'unsafe-eval'");
  });

  it("요청마다 nonce 가 다르고, 같은 nonce 가 CSP 와 요청 헤더(x-nonce)에 실린다", () => {
    vi.stubEnv("NODE_ENV", "production");
    const nonce = (res: Response) => /'nonce-([^']+)'/.exec(csp(res))?.[1];
    const a = call();
    const b = call();
    expect(nonce(a)).toBeTruthy();
    expect(nonce(a)).not.toBe(nonce(b));
    // NextResponse.next({request:{headers}}) 는 덮어쓴 요청 헤더 이름을 이 응답 헤더에 싣는다
    expect(a.headers.get("x-middleware-override-headers") ?? "").toContain("x-nonce");
    expect(a.headers.get("x-middleware-request-x-nonce")).toBe(nonce(a));
  });

  it("matcher: 화면 경로에는 걸리고 api·정적 자원에는 걸리지 않는다", () => {
    const re = new RegExp(`^${config.matcher[0]}$`);
    for (const ok of ["/", "/r/abc", "/ops", "/guest"]) expect(re.test(ok)).toBe(true);
    for (const skip of ["/api/v1/me", "/_next/static/x.js", "/fonts/a.woff2", "/icon.svg", "/manifest.webmanifest"]) expect(re.test(skip)).toBe(false);
  });
});

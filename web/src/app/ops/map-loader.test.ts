import { test, expect, vi } from "vitest";
import { prepareSdk } from "./map-loader";
vi.mock("@/components/ui", () => ({ Skeleton: () => null }));
test("SDK 로딩 동안 document.namespaces만 거부하고 종료 시 복원한다", async () => {
  const original = globalThis.eval;
  vi.stubGlobal("window", { eval: original });
  vi.stubEnv("NODE_ENV", "production");
  try {
    const sdk = prepareSdk();
    expect(() => window.eval("document.namespaces")).toThrow(EvalError);
    expect(window.eval("6 * 7")).toBe(42);
    expect(window.eval('"document.namespaces"')).toBe("document.namespaces");
    sdk.onError();
    expect(await sdk.result).toBe("failed");
    expect(window.eval).toBe(original);
  } finally {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  }
});
